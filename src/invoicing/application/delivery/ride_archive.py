from collections.abc import Callable
from hashlib import sha256

from invoicing.application.delivery.ride_artifact import (
    RIDE_DIGEST_TAG,
    ride_key,
    valid_ride_digest,
)
from invoicing.application.delivery.ride_request import RideRequest
from invoicing.application.templates.ride_template import RideTemplate
from invoicing.application.templates.template_archive import TemplateArchive
from invoicing.application.templates.template_channel import TemplateChannel
from invoicing.application.templates.template_pin import TemplatePin
from invoicing.application.templates.template_scope import TemplateScope
from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.ride_renderer import RideRenderer


class RideArchive:
    def __init__(
        self,
        store: ObjectStore,
        renderer: RideRenderer,
        template_renderer: Callable[[RideTemplate, bytes | None], RideRenderer] | None = None,
    ) -> None:
        self._store = store
        self._renderer = renderer
        self._template_renderer = template_renderer

    def generate(self, request: RideRequest) -> ObjectRef:
        key = ride_key(request.progress, authorized=request.authorized)
        signed = request.signed.content(self._store)
        existing = self._archived(key)
        if existing is not None:
            return existing
        content = self._select_renderer(key, request).render(
            signed,
            authorization_number=request.authorization_number,
            authorization_timestamp=request.authorization_timestamp,
        )
        try:
            return self._store.put_if_absent(
                key, content, tags={RIDE_DIGEST_TAG: sha256(content).hexdigest()}
            )
        except PreconditionFailed:
            existing = self._archived(key)
            if existing is None:
                raise
            return existing

    def _select_renderer(self, key: str, request: RideRequest) -> RideRenderer:
        if self._template_renderer is None:
            if request.template is not None or request.recover_only:
                raise ValueError("RIDE template renderer is unavailable")
            return self._renderer
        target = request.progress.target
        scope = TemplateScope(target.environment, target.issuer_id)
        archive = TemplateArchive(self._store)
        snapshot = TemplatePin(self._store).select(
            f"{key}.template.json",
            request.template_candidate,
            lambda evidence: archive.load(scope, TemplateChannel.RIDE, evidence),
        )
        if snapshot is None:
            return self._renderer
        style = snapshot.revision.template
        if not isinstance(style, RideTemplate):
            raise ValueError("Invalid RIDE template channel")
        return self._template_renderer(style, snapshot.logo)

    def _archived(self, key: str) -> ObjectRef | None:
        stored = self._store.get(key)
        if stored is None:
            return None
        if not valid_ride_digest(stored):
            raise ValueError("Invalid archived RIDE integrity")
        return stored.reference
