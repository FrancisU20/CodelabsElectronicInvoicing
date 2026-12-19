from collections.abc import Iterator

from invoicing.adapters.s3.s3_object_store import S3ObjectStore
from invoicing.ports.objects.object_ref import ObjectRef


class MeasuredManifest(S3ObjectStore):
    offset = 0

    def lines(self, reference: ObjectRef, *, span: range | None = None) -> Iterator[str]:
        self.offset = span.start if span else 0
        yield from super().lines(reference, span=span)
