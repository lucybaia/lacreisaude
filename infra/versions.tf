terraform {
  required_version = ">= 1.9"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # Estado remoto com criptografia e lock nativo do S3. Configurar com:
  #   terraform init -backend-config="bucket=<bucket>" -backend-config="key=lacrei/terraform.tfstate" \
  #                  -backend-config="region=us-east-1"
  backend "s3" {
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = var.project
      Environment = var.environment
      ManagedBy   = "terraform"
    }
  }
}
