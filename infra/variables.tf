variable "aws_region" {
  description = "Região AWS."
  type        = string
  default     = "us-east-1"
}

variable "project" {
  description = "Prefixo dos nomes dos recursos."
  type        = string
  default     = "lacrei-api"
}

variable "environment" {
  description = "Nome do ambiente (staging, production...)."
  type        = string
  default     = "production"
}

variable "github_repository" {
  description = "Repositório no formato owner/nome, autorizado a assumir a role de deploy via OIDC."
  type        = string
}

variable "domain_name" {
  description = "Domínio público da API (ex.: api.exemplo.com.br)."
  type        = string
}

variable "certificate_arn" {
  description = "ARN do certificado ACM (TLS) para o domínio, na mesma região do ALB."
  type        = string
}

variable "image_tag" {
  description = "Tag inicial da imagem. Depois do primeiro apply, o pipeline de deploy gerencia a imagem."
  type        = string
  default     = "bootstrap"
}

variable "cors_allowed_origins" {
  description = "Origens permitidas no CORS (lista explícita, sem curinga)."
  type        = list(string)
  default     = []
}

variable "alarm_email" {
  description = "E-mail que recebe os alertas do SNS (precisa confirmar a inscrição)."
  type        = string
}

variable "desired_count" {
  description = "Número de tasks. 2+ em produção para alta disponibilidade."
  type        = number
  default     = 1
}

variable "log_retention_days" {
  description = "Retenção dos logs no CloudWatch."
  type        = number
  default     = 30
}
