from typing import Protocol

from invoicing.application.delivery.ride_request import RideRequest
from invoicing.ports.objects.object_ref import ObjectRef


class RideGenerator(Protocol):
    def generate(self, request: RideRequest) -> ObjectRef: ...
