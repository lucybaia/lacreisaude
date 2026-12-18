# O Terraform cria só o "cofre"; o valor é gravado fora do Terraform para não ficar no state:
#   aws secretsmanager put-secret-value --secret-id lacrei-api/django-secret-key \
#     --secret-string "$(python -c 'import secrets; print(secrets.token_urlsafe(50))')"
resource "aws_secretsmanager_secret" "django_secret_key" {
  name                    = "${var.project}/django-secret-key"
  description             = "SECRET_KEY do Django, injetada na task do ECS em runtime"
  recovery_window_in_days = 7
}
