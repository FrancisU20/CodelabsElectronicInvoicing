from dataclasses import dataclass

from infra.deployment_names import storage_name


@dataclass(frozen=True, slots=True)
class ReplicationTarget:
    environment: str
    account: str
    region: str
    key_arn: str

    def bucket_arn(self, purpose: str) -> str:
        return f"arn:aws:s3:::{storage_name(self.environment, purpose, self.account, self.region)}"
