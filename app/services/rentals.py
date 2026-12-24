import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

from app.clock import Clock
from app.db import SessionFactory, transaction
from app.errors import ConflictError, InvalidInputError, NotFoundError
from app.models import Car, CarStatus, Rental
from app.repositories.cars import CarRepository
from app.repositories.rentals import RentalRepository, RentalState
from app.services.views import RentalView, rental_state

logger = logging.getLogger(__name__)


@dataclass
class _Locked:
    """A rental and its car, both read after the car was locked."""

    cars: CarRepository
    rentals: RentalRepository
    car: Car
    rental: Rental
    state: RentalState


class RentalService:
    """The life of a rental: book, pick up, extend, return, cancel.

    Every method that writes is one transaction and locks the car row first. Requests for the same
    car therefore run one after the other, in the same order, which also rules out deadlocks.
    """

    def __init__(self, sessions: SessionFactory, clock: Clock) -> None:
        self._sessions = sessions
        self._clock = clock

    def rent_now(self, car_id: int, customer_name: str, end_date: date) -> RentalView:
        """The customer is at the desk: book from today and hand over the car, or do neither."""
        today = self._clock.today()
        with transaction(self._sessions) as session:
            car, rental = self._create(session, car_id, customer_name, today, end_date)
            self._hand_over(CarRepository(session), RentalRepository(session), rental)
            view = self._view(session, rental.id, car)
        logger.info("rental.started", extra={"rental_id": view.id, "car_id": car_id})
        return view

    def book(self, car_id: int, customer_name: str, start_date: date, end_date: date) -> RentalView:
        """Reserve the car for given dates. It stays on the lot until pickup."""
        with transaction(self._sessions) as session:
            car, rental = self._create(session, car_id, customer_name, start_date, end_date)
            view = self._view(session, rental.id, car)
        logger.info("rental.booked", extra={"rental_id": view.id, "car_id": car_id})
        return view

    def pick_up(self, rental_id: int) -> RentalView:
        with self._locked(rental_id) as (session, it):
            if it.state != RentalState.BOOKED:
                raise ConflictError(f"The rental is {it.state}, so it cannot be picked up.")
            if self._clock.today() < it.rental.start_date:
                raise ConflictError("The booking has not started yet.")
            self._hand_over(it.cars, it.rentals, it.rental)
            view = self._view(session, rental_id, it.car)
        logger.info("rental.picked_up", extra={"rental_id": rental_id, "car_id": view.car_id})
        return view

    def return_car(self, rental_id: int) -> RentalView:
        with self._locked(rental_id) as (session, it):
            if it.state != RentalState.ACTIVE:
                raise ConflictError(f"The rental is {it.state}, so the car cannot be returned.")
            _must(it.cars.change_status(it.car.id, CarStatus.IN_USE, CarStatus.AVAILABLE))
            _must(it.rentals.mark_returned(rental_id, self._clock.now()))
            view = self._view(session, rental_id, it.car)
        logger.info("rental.returned", extra={"rental_id": rental_id, "car_id": view.car_id})
        return view

    def extend(self, rental_id: int, end_date: date) -> RentalView:
        """Move the planned return to a later day, if nobody else has the car by then."""
        today = self._clock.today()
        with self._locked(rental_id) as (session, it):
            if it.state not in (RentalState.BOOKED, RentalState.ACTIVE):
                raise ConflictError(f"The rental is {it.state}, so it cannot be extended.")
            if end_date <= it.rental.end_date or end_date <= today:
                raise InvalidInputError("The new end date must be later than the current one.")
            # Only another customer's booking can stand in the way, which the database checks.
            _must(it.rentals.set_end_date(rental_id, end_date))
            view = self._view(session, rental_id, it.car)
        logger.info("rental.extended", extra={"rental_id": rental_id, "car_id": view.car_id})
        return view

    def cancel(self, rental_id: int) -> RentalView:
        """Cancel a booking that was not picked up.

        An expired one can be cancelled too. The database still holds its past dates, which can
        stand in the way of extending a late rental.
        """
        with self._locked(rental_id) as (session, it):
            if it.state not in (RentalState.BOOKED, RentalState.EXPIRED):
                raise ConflictError(f"The rental is {it.state}, so it cannot be cancelled.")
            _must(it.rentals.mark_cancelled(rental_id, self._clock.now()))
            view = self._view(session, rental_id, it.car)
        logger.info("rental.cancelled", extra={"rental_id": rental_id, "car_id": view.car_id})
        return view

    def get(self, rental_id: int) -> RentalView:
        with transaction(self._sessions) as session:
            rental = RentalRepository(session).get(rental_id)
            if rental is None:
                raise NotFoundError(f"Rental {rental_id} does not exist.")
            car = session.get_one(Car, rental.car_id)
            return RentalView.of(rental, car, self._clock.today())

    def list_rentals(
        self,
        state: RentalState | None = None,
        car_id: int | None = None,
        limit: int | None = 100,
        offset: int = 0,
    ) -> list[RentalView]:
        today = self._clock.today()
        with transaction(self._sessions) as session:
            rows = RentalRepository(session).list_with_cars(today, state, car_id, limit, offset)
            return [RentalView.of(rental, car, today) for rental, car in rows]

    def _create(
        self, session: Session, car_id: int, customer_name: str, start: date, end: date
    ) -> tuple[Car, Rental]:
        today = self._clock.today()
        if start < today:
            raise InvalidInputError("The start date cannot be in the past.")
        if end <= start:
            raise InvalidInputError("The end date must be after the start date.")
        cars = CarRepository(session)
        car = cars.lock(car_id)
        if car is None:
            raise NotFoundError(f"Car {car_id} does not exist.")
        if not cars.is_free_for(car_id, start, end, today):
            raise ConflictError("The car is not free for these dates.")
        rental = Rental(car_id=car_id, customer_name=customer_name, start_date=start, end_date=end)
        RentalRepository(session).add(rental)
        return car, rental

    def _hand_over(self, cars: CarRepository, rentals: RentalRepository, rental: Rental) -> None:
        if not cars.change_status(rental.car_id, CarStatus.AVAILABLE, CarStatus.IN_USE):
            raise ConflictError("The car is not on the lot: it is in use or in maintenance.")
        _must(rentals.mark_picked_up(rental.id, self._clock.now()))

    @contextmanager
    def _locked(self, rental_id: int) -> Iterator[tuple[Session, _Locked]]:
        """Find the rental's car, lock it, and only then read the rental."""
        with transaction(self._sessions) as session:
            cars, rentals = CarRepository(session), RentalRepository(session)
            car_id = rentals.car_id_of(rental_id)
            if car_id is None:
                raise NotFoundError(f"Rental {rental_id} does not exist.")
            car = cars.lock(car_id)
            if car is None:
                raise ConflictError("The rental belongs to a deleted car and is closed.")
            rental = rentals.get(rental_id)
            assert rental is not None  # Rentals are never deleted.
            state = rental_state(rental, self._clock.today())
            yield session, _Locked(cars, rentals, car, rental, state)

    def _view(self, session: Session, rental_id: int, car: Car) -> RentalView:
        rental = RentalRepository(session).get(rental_id)
        assert rental is not None
        return RentalView.of(rental, car, self._clock.today())


def _must(changed: bool) -> None:
    """The state was checked under the lock, so a refused write means something bypassed it."""
    if not changed:
        raise ConflictError("The rental or car has just changed. Check it and try again.")
