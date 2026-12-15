from json import dumps

from aws_lambda_powertools.utilities.typing import LambdaContext

from invoicing.application.admission.admission_sweep import AdmissionSweep
from invoicing.composition.runtime import Runtime

CHECKPOINT_MARGIN_MS = 30000


def handler(event: dict[str, str], context: LambdaContext) -> None:
    runtime = Runtime()
    sweep = AdmissionSweep(runtime.objects(), runtime.store, runtime.clock.now())
    after = sweep.scan(
        runtime.environment,
        event.get("after", ""),
        lambda: context.get_remaining_time_in_millis() > CHECKPOINT_MARGIN_MS,
    )
    if after:
        runtime.session.client("lambda").invoke(
            FunctionName=context.function_name,
            InvocationType="Event",
            Payload=dumps({"after": after}).encode(),
        )
