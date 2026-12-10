from base64 import b64decode

import xmlsec
from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding
from lxml import etree
from xmlsec import constants

from tools.xades_spike.invoice import DOCUMENT_ID, DS, parse_xml

XADES = "{http://uri.etsi.org/01903/v1.3.2#}"
PROPERTIES_TYPE = "http://uri.etsi.org/01903#SignedProperties"
ENVELOPED = "http://www.w3.org/2000/09/xmldsig#enveloped-signature"
RSA_SHA1 = "http://www.w3.org/2000/09/xmldsig#rsa-sha1"
XML_TRANSFORMS = (
    constants.TransformInclC14N,
    constants.TransformInclC14N11,
    constants.TransformExclC14N,
)


def verify_signature(signed_bytes: bytes, certificate: x509.Certificate) -> str:
    root = parse_xml(signed_bytes)
    signatures = root.findall(f".//{DS}Signature")
    if root.get("id") != DOCUMENT_ID or len(signatures) != 1 or signatures[0].getparent() != root:
        raise ValueError("Expected one enveloped signature")
    signature = signatures[0]
    _check_references(root, signature)
    embedded = signature.findtext(f"{DS}KeyInfo/{DS}X509Data/{DS}X509Certificate", "")
    if b64decode(embedded) != certificate.public_bytes(Encoding.DER):
        raise ValueError("Embedded certificate does not match the signing identity")
    xmlsec.tree.add_ids(root, ["id", "Id"])
    context = xmlsec.SignatureContext()
    context.key = xmlsec.Key.from_memory(
        certificate.public_bytes(Encoding.PEM), constants.KeyDataFormatCertPem
    )
    tuple(
        map(
            context.enable_reference_transform,
            (
                *XML_TRANSFORMS,
                constants.TransformEnveloped,
                constants.TransformSha1,
                constants.TransformSha256,
            ),
        )
    )
    tuple(
        map(
            context.enable_signature_transform,
            (*XML_TRANSFORMS, constants.TransformRsaSha1, constants.TransformRsaSha256),
        )
    )
    context.verify(signature)
    method = signature.find(f"{DS}SignedInfo/{DS}SignatureMethod")
    if method is None:
        raise ValueError("Missing signature algorithm")
    return method.get("Algorithm", "")


def _check_references(root: etree._Element, signature: etree._Element) -> None:
    qualifying = signature.find(f"{DS}Object/{XADES}QualifyingProperties")
    if qualifying is None or not signature.get("Id"):
        raise ValueError("Expected XAdES 1.3.2 qualifying properties")
    if qualifying.get("Target") != f"#{signature.get('Id')}":
        raise ValueError("XAdES properties must target the signature")
    properties = qualifying.find(f"{XADES}SignedProperties")
    key_info = signature.find(f"{DS}KeyInfo")
    if properties is None or key_info is None or not properties.get("Id") or not key_info.get("Id"):
        raise ValueError("Expected identifiable XAdES 1.3.2 properties and KeyInfo")
    ids = root.xpath("//@id | //@Id | //@ID | //@xml:id")
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate XML identifiers")
    references = signature.findall(f"{DS}SignedInfo/{DS}Reference")
    document_uri = f"#{DOCUMENT_ID}"
    expected = {document_uri, f"#{properties.get('Id')}", f"#{key_info.get('Id')}"}
    if (
        len(references) != len(expected)
        or {reference.get("URI") for reference in references} != expected
    ):
        raise ValueError("Unexpected signature references")
    if not any(
        reference.get("URI") == f"#{properties.get('Id')}"
        and reference.get("Type") == PROPERTIES_TYPE
        for reference in references
    ):
        raise ValueError("Missing signed XAdES properties reference")
    if not any(
        reference.get("URI") == document_uri
        and any(
            transform.get("Algorithm") == ENVELOPED
            for transform in reference.findall(f"{DS}Transforms/{DS}Transform")
        )
        for reference in references
    ):
        raise ValueError("Missing enveloped document reference")
