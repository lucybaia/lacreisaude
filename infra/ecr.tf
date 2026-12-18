resource "aws_ecr_repository" "app" {
  name = var.project
  # Tags imutáveis: uma tag (SHA do commit) sempre aponta para a mesma imagem,
  # o que torna o rollback previsível e auditável.
  image_tag_mutability = "IMMUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }

  encryption_configuration {
    encryption_type = "KMS"
  }
}

# Mantém as 30 imagens mais recentes (janela de rollback) e controla custo.
resource "aws_ecr_lifecycle_policy" "app" {
  repository = aws_ecr_repository.app.name
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Manter as 30 imagens mais recentes"
      selection = {
        tagStatus   = "any"
        countType   = "imageCountMoreThan"
        countNumber = 30
      }
      action = { type = "expire" }
    }]
  })
}
