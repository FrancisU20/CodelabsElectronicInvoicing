from unittest.mock import Mock

import pytest

from invoicing.adapters.s3.s3_download_url_signer import S3DownloadUrlSigner
from invoicing.ports.objects.object_ref import ObjectRef


@pytest.mark.arch("§9")
def test_s3_presigns_the_exact_version_without_response_caching() -> None:
    client = Mock()
    client.generate_presigned_url.return_value = "https://fixture.invalid/presigned"
    signer = S3DownloadUrlSigner(client, "fixture-evidence")
    reference = ObjectRef("authorized/fixture.xml.gz", "archived-fixture-version")

    assert signer.sign(reference, 297) == "https://fixture.invalid/presigned"
    client.generate_presigned_url.assert_called_once_with(
        "get_object",
        Params={
            "Bucket": "fixture-evidence",
            "Key": reference.key,
            "VersionId": reference.version_id,
            "ResponseCacheControl": "no-store",
        },
        ExpiresIn=297,
    )
