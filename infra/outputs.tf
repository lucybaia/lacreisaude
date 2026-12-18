output "alb_dns_name" {
  description = "Crie um registro CNAME/ALIAS do domínio apontando para este endereço."
  value       = aws_lb.this.dns_name
}

output "ecr_repository_url" {
  value = aws_ecr_repository.app.repository_url
}

# Valores para configurar em Settings > Secrets and variables > Actions > Variables.
output "github_actions_variables" {
  value = {
    AWS_REGION          = var.aws_region
    AWS_DEPLOY_ROLE_ARN = aws_iam_role.github_deploy.arn
    ECR_REPOSITORY      = aws_ecr_repository.app.name
    ECS_CLUSTER         = aws_ecs_cluster.this.name
    ECS_SERVICE         = aws_ecs_service.app.name
    APP_URL             = "https://${var.domain_name}"
  }
}
