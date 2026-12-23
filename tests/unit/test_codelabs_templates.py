from dataclasses import replace
from io import BytesIO
from re import findall
from unittest.mock import Mock

import pytest
from lxml import etree
from PIL import Image

from invoicing.adapters.email.delivery_notice_fields import delivery_notice_fields
from invoicing.adapters.ride.branded_invoice_layout import BrandedInvoiceLayout
from invoicing.adapters.ride.invoice_ride import InvoiceRide
from invoicing.application.delivery.notice_email_template import NoticeEmailTemplate
from invoicing.application.templates.authorization_notice import (
    AUTHORIZATION_CONFIRMED,
    AUTHORIZATION_PENDING,
    AuthorizationNotice,
)
from invoicing.application.templates.render_invoice_email import render_invoice_email
from invoicing.application.templates.template_catalog import OWNER, TENANT, TemplateCatalog
from invoicing.application.templates.template_channel import TemplateChannel
from invoicing.application.templates.template_publication import TemplatePublication
from invoicing.application.templates.template_revision import TemplateRevision
from invoicing.application.templates.template_scope import TemplateScope
from invoicing.application.templates.template_snapshot import TemplateSnapshot
from invoicing.domain.document_family import DocumentFamily
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_put import StatePut
from tests.acceptance.test_delivery_guards import NOTICE
from tests.fakes.memory_state_store import MemoryStateStore
from tools.preview_delivery_templates import (
    BRAND,
    FIXTURE,
    email_template,
    invoice_fields,
    ride_template,
)

TENANT_ID = "codelabs"
CATALOG_SCOPE = TemplateScope(FiscalEnvironment.CERTIFICATION, "codelabs-fixture")


@pytest.mark.arch("§9 §10.5")
def test_codelabs_template_definitions_can_be_published_by_the_owner() -> None:
    state = MemoryStateStore()
    state.transact((StatePut(StateItem(CATALOG_SCOPE.key(OWNER), {TENANT: TENANT_ID})),))
    catalog = TemplateCatalog(state)
    email = TemplateRevision(1, email_template())
    ride = TemplateRevision(1, ride_template())
    catalog.save_draft(CATALOG_SCOPE, TENANT_ID, email)
    catalog.save_draft(CATALOG_SCOPE, TENANT_ID, ride)
    catalog.publish(
        CATALOG_SCOPE,
        TENANT_ID,
        TemplatePublication(TemplateChannel.EMAIL, 1, 0, "operations-fixture"),
    )
    catalog.publish(
        CATALOG_SCOPE,
        TENANT_ID,
        TemplatePublication(TemplateChannel.RIDE, 1, 0, "operations-fixture"),
    )

    published_email = catalog.published(CATALOG_SCOPE, TemplateChannel.EMAIL)
    published_ride = catalog.published(CATALOG_SCOPE, TemplateChannel.RIDE)
    assert published_email is not None and published_email.revision == email
    assert published_ride is not None and published_ride.revision == ride


@pytest.mark.arch("§9")
def test_codelabs_email_renders_amount_and_escapes_customer_name() -> None:
    fields = replace(
        invoice_fields(FIXTURE.read_bytes(), authorized=True), customer_name="<Client & Partner>"
    )

    email = render_invoice_email(email_template(), fields)

    assert "&lt;Client &amp; Partner&gt;" in email.html
    assert "<Client & Partner>" not in email.html
    assert ">Total</th>" in email.html and "Total: USD 103.50" in email.text
    assert "USD 103.50" in email.html and "USD 103.50" in email.text
    assert fields.invoice_number in email.subject


@pytest.mark.arch("§9 §10.5")
@pytest.mark.parametrize(
    ("authorized", "shown", "hidden"),
    [
        (False, AUTHORIZATION_PENDING, AUTHORIZATION_CONFIRMED),
        (True, AUTHORIZATION_CONFIRMED, AUTHORIZATION_PENDING),
    ],
    ids=["pending", "confirmed"],
)
def test_codelabs_email_states_the_authorization_progress(
    authorized: bool, shown: AuthorizationNotice, hidden: AuthorizationNotice
) -> None:
    content = Mock(return_value=FIXTURE.read_bytes())
    fields = delivery_notice_fields(content, replace(NOTICE, authorized=authorized))

    email = render_invoice_email(email_template(), fields)

    assert shown.label in email.subject and hidden.label not in email.subject
    assert shown.message in email.html and shown.message in email.text
    assert hidden.message not in email.html + email.text


@pytest.mark.arch("§10.5")
def test_codelabs_ride_renders_the_synthetic_invoice_with_brand_asset() -> None:
    logo = (BRAND / "logo.png").read_bytes()
    with Image.open(BytesIO(logo)) as image:
        image.verify()

    pdf = InvoiceRide(BrandedInvoiceLayout(ride_template(), logo)).render(FIXTURE.read_bytes())

    assert pdf.startswith(b"%PDF-")


@pytest.mark.arch("§10.5")
def test_codelabs_ride_paginates_a_long_payment_section() -> None:
    invoice = etree.fromstring(FIXTURE.read_bytes())
    payment_list = invoice.find("infoFactura/pagos")
    assert payment_list is not None
    payment = etree.tostring(payment_list[0])
    payment_list.extend(etree.fromstring(payment) for entry in range(125))
    layout = BrandedInvoiceLayout(ride_template(), (BRAND / "logo.png").read_bytes())

    pdf = InvoiceRide(layout).render(etree.tostring(invoice))

    assert len(findall(rb"/Type /Page\b", pdf)) > 1


@pytest.mark.arch("§10.3 §10.5")
def test_credit_note_email_uses_the_published_template() -> None:
    snapshot = TemplateSnapshot(CATALOG_SCOPE, TemplateRevision(1, email_template()))
    journal = Mock(pin_email=Mock(return_value=snapshot))
    fields = replace(
        invoice_fields(FIXTURE.read_bytes(), authorized=True),
        document_title="Nota de crédito electrónica",
    )
    renderer = NoticeEmailTemplate(Mock(), Mock(), journal, Mock(return_value=fields))

    content = renderer.render(replace(NOTICE, family=DocumentFamily.CREDIT_NOTE))

    assert content is not None
    assert fields.document_title in content.subject and fields.document_title in content.html
