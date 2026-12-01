from services.email_service import EmailService


def test_email_service_wraps_html_with_mymanagerh_branding():
    message = EmailService()._build_message(
        to="person@example.com",
        subject="Firma pendiente",
        body_html="<html><body style='font-family:Arial'><h1>Revisá tu recibo</h1><p>Tenés un documento pendiente.</p></body></html>",
    )

    body = message.get_payload(decode=True).decode("utf-8")

    assert "MyManageRH" in body
    assert "background:#f4f6fa" in body
    assert "Revisá tu recibo" in body
    assert "<body style='font-family:Arial'>" not in body
    assert body.index("MyManageRH") < body.index("Revisá tu recibo")


def test_email_branding_wraps_fragments_without_removing_content():
    body = EmailService._apply_brand_layout("<p>Documento laboral adjunto.</p>")

    assert "<html lang=\"es\">" in body
    assert "<p>Documento laboral adjunto.</p>" in body
