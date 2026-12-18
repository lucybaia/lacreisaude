# Lacrei Saúde: Desafio Técnico DevOps

API Django mínima (`/health`), containerizada e entregue por um pipeline CI/CD no GitHub Actions com **lint (Ruff) → testes (pytest) → build da imagem Docker → scan de segurança (Trivy)**. Inclui Terraform para AWS (ECS Fargate + ALB com HTTPS + Secrets Manager + CloudWatch + SNS) e workflows de deploy e rollback via OIDC.

> Os dados da Lacrei Saúde são dados de saúde, sensíveis pela LGPD (art. 5º, II). Toda decisão abaixo parte disso: **seguro por padrão**, menor privilégio e nenhum segredo no Git.

## Sumário

1. [Stack](#1-stack)
2. [Estrutura do repositório](#2-estrutura-do-repositório)
3. [Como rodar (local e Docker)](#3-como-rodar)
4. [Pipeline CI/CD](#4-pipeline-cicd)
5. [Arquitetura de deploy na AWS](#5-arquitetura-de-deploy-na-aws)
6. [Como faria o deploy](#6-como-faria-o-deploy)
7. [Proposta de rollback](#7-proposta-de-rollback)
8. [Segurança: checklist aplicado](#8-segurança-checklist-aplicado)
9. [Observabilidade](#9-observabilidade)
10. [Diário de bordo: erros, decisões e melhorias](#10-diário-de-bordo)
11. [Uso de IA e refatoração](#11-uso-de-ia-e-refatoração)

---

## 1. Stack

| Camada | Escolha | Por quê |
|---|---|---|
| Linguagem | Python 3.13 | Referência do desafio |
| Framework | Django 5.2 LTS | Suporte de segurança estendido (LTS) |
| Servidor | Gunicorn | Servidor WSGI de produção; `runserver` não é para produção |
| CORS | django-cors-headers | Lista explícita de origens via variável de ambiente |
| Dependências | pip + `requirements*.txt` com versões fixas | Simples e reprodutível; Ruff e pytest configurados no `pyproject.toml` |
| Lint/format | Ruff | Lint + regras de segurança (`S`, flake8-bandit) + format |
| Testes | pytest + pytest-django + pytest-cov | Cobertura mínima de 90% obrigatória no CI |
| Container | `python:3.13-slim`, multi-stage, usuário não-root | Imagem enxuta e com superfície de ataque menor |
| CI/CD | GitHub Actions | Pedido no desafio |
| Segurança | Trivy (imagem, dependências, segredos, IaC) | Scan gratuito e abrangente |
| IaC | Terraform (AWS provider 6.x) | Bônus: infraestrutura declarativa e revisável em PR |

## 2. Estrutura do repositório

```
.
├── .github/workflows/
│   ├── ci.yml            # Lint, testes, scan, build + smoke test da imagem, Terraform validate
│   ├── deploy.yml        # CD: push no ECR + deploy no ECS (OIDC, aprovação manual)
│   └── rollback.yml      # Rollback manual para uma revisão anterior
├── app/
│   ├── core/             # settings.py, urls.py, wsgi.py
│   ├── health/           # Endpoint /health
│   └── manage.py
├── infra/                # Terraform (ECR, ECS Fargate, ALB/HTTPS, IAM, Secrets Manager, CloudWatch, SNS)
├── tests/                # Testes automatizados
├── .dockerignore
├── .env.example          # Placeholders, nenhum valor real
├── .gitignore
├── .trivyignore          # Exceções justificadas do scanner (vazio por enquanto)
├── Dockerfile
├── pyproject.toml        # Configuração do Ruff, pytest e coverage
├── requirements.txt      # Produção
└── requirements-dev.txt  # Desenvolvimento / CI
```

## 3. Como rodar

### Endpoint

```http
GET /health
```

```json
{"status": "ok", "version": "<sha do commit>", "checks": {"database": "ok"}}
```

Responde **200** quando está saudável e **503** (`"status": "degraded"`) se o banco não responder. Em caso de erro, não expõe detalhes internos ao cliente. Aceita só `GET` (outros métodos recebem 405).

### Pré-requisitos

- Python 3.13
- Docker 24+ (opcional, para rodar em container)

### Local (sem Docker)

```bash
git clone https://github.com/<seu-usuario>/lacrei-devops-challenge.git
cd lacrei-devops-challenge

python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt

cp .env.example .env                 # edite e gere uma DJANGO_SECRET_KEY real
set -a && source .env && set +a      # carrega as variáveis no shell (bash/zsh)

python app/manage.py runserver
curl http://127.0.0.1:8000/health
```

> Para desenvolvimento rápido, `DJANGO_DEBUG=True` dispensa a `DJANGO_SECRET_KEY` (o app gera uma chave efêmera a cada start). Com `DEBUG=False` e sem chave, a aplicação **se recusa a subir**: ela falha de forma segura.

### Qualidade e testes

```bash
export DJANGO_SECRET_KEY=qualquer-valor-de-teste
ruff check .
ruff format --check .
pytest                                # inclui relatório de cobertura (mínimo 90%)
DJANGO_ALLOWED_HOSTS=api.example.com python app/manage.py check --deploy --fail-level WARNING
```

### Com Docker

```bash
cp .env.example .env                  # preencha DJANGO_SECRET_KEY

docker build -t lacrei-api:local --build-arg APP_VERSION=local .

# Mesmo hardening usado em produção: FS somente leitura, sem capabilities, sem escalonamento
docker run --rm -p 8000:8000 --env-file .env \
  --read-only --tmpfs /tmp \
  --cap-drop ALL --security-opt no-new-privileges \
  lacrei-api:local

curl http://localhost:8000/health
docker inspect --format '{{.State.Health.Status}}' <container>   # HEALTHCHECK embutido
```

Os logs saem direto em `stdout`/`stderr` (`docker logs -f <container>`).

## 4. Pipeline CI/CD

### Visão geral

```mermaid
flowchart LR
    dev([Push / Pull Request<br/>na main]) --> lint & test & scan & tf

    subgraph CI ["CI (ci.yml)"]
        lint["Lint<br/>ruff check + ruff format --check"]
        test["Testes<br/>manage.py check --deploy<br/>pytest + cobertura ≥ 90%"]
        scan["Scan do repositório<br/>Trivy: segredos + CVEs (bloqueia)<br/>misconfig IaC (relatório)"]
        tf["Terraform<br/>fmt -check + validate"]
        build["Docker<br/>build multi-stage<br/>smoke test /health (read-only, não-root)<br/>Trivy na imagem (bloqueia)"]
        lint --> build
        test --> build
    end

    build -- "main verde" --> gate{{"Aprovação manual<br/>(environment: production)"}}

    subgraph CD ["CD (deploy.yml)"]
        gate --> oidc["OIDC → role IAM temporária"]
        oidc --> push["Build + push no ECR<br/>tag = SHA do commit (imutável)"]
        push --> td["Nova revisão da<br/>Task Definition"]
        td --> ecs["ECS rolling update<br/>+ circuit breaker"]
        ecs --> smoke["Smoke test HTTPS<br/>/health"]
    end

    ecs -. "tasks não saudáveis" .-> auto["Rollback automático<br/>para a revisão anterior"]
```

### Jobs do CI (`.github/workflows/ci.yml`)

| Job | O que faz | Bloqueia o merge? |
|---|---|---|
| **Lint (Ruff)** | `ruff check` (inclui regras de segurança `S`) e `ruff format --check` | Sim |
| **Testes** | `manage.py check --deploy` (checagens de segurança do Django) + `pytest` com cobertura mínima de 90%; publica JUnit e coverage como artefatos | Sim |
| **Scan do repositório** | Trivy: segredos vazados e CVEs em dependências (bloqueante); misconfig em Dockerfile/Terraform (relatório) | Sim (segredos/CVEs) |
| **Docker** | Build multi-stage com cache do GHA, sobe o container com `--read-only --cap-drop ALL`, testa `/health`, confere se o UID não é 0 e roda o Trivy na imagem | Sim |
| **Terraform** | `fmt -check`, `init -backend=false`, `validate` (sem credenciais AWS) | Sim |

`lint`, `test`, `security-scan` e `terraform` rodam **em paralelo**; o `docker` só roda se lint e testes passarem.

### Boas práticas aplicadas no pipeline

- **`permissions: contents: read`** no topo: o `GITHUB_TOKEN` não consegue escrever no repositório.
- **Actions fixadas por SHA de commit** (com a tag em comentário). Uma tag pode ser reescrita por quem controla o repositório da action; o SHA não. Isso protege contra ataques de supply chain em actions de terceiros.
- **`persist-credentials: false`** no checkout: o token não fica gravado no `.git/config` do runner.
- **SECRET_KEY de teste gerada a cada execução** e mascarada no log (`::add-mask::`). Não existe chave fixa no repositório.
- **`concurrency`**: cancela execuções antigas do mesmo PR. No deploy, enfileira (nunca cancela um deploy no meio).
- **`timeout-minutes`** em todos os jobs, para um job travado não consumir minutos à toa.
- **Cache** do pip e das camadas do Docker (`type=gha`).

### Configuração recomendada no GitHub

- **Branch protection** na `main`: PR obrigatório, 1 aprovação, status checks obrigatórios (todos os jobs do CI), sem push direto.
- **Environment `production`** com *required reviewers*: o deploy fica pausado até alguém aprovar.
- **Variables** (não são segredos, por isso não ficam em Secrets): `AWS_REGION`, `AWS_DEPLOY_ROLE_ARN`, `ECR_REPOSITORY`, `ECS_CLUSTER`, `ECS_SERVICE`, `APP_URL`. Todos saem do `terraform output github_actions_variables`.
- **Secrets**: nenhum é necessário. A autenticação na AWS é por **OIDC**, então não existe `AWS_ACCESS_KEY_ID` guardado no GitHub. Se um dia for preciso (ex.: webhook do Slack), ele vai em *Environment secrets* do `production`, nunca em *Repository secrets*.
- Ativar **Secret scanning + Push protection** e **Dependabot** (alertas e updates de actions/pip/Docker).

## 5. Arquitetura de deploy na AWS

```mermaid
flowchart LR
    user([Usuária/o]) -- "HTTPS 443<br/>(HTTP 80 → 301)" --> alb

    subgraph AWS ["AWS (us-east-1)"]
        acm[["ACM<br/>certificado TLS"]] -.-> alb
        alb["Application Load Balancer<br/>TLS 1.2/1.3<br/>SG: 80/443 públicos"]

        subgraph ECS ["ECS Fargate"]
            task["Task: Gunicorn + Django<br/>UID 10001, FS read-only,<br/>capabilities drop ALL<br/>SG: 8000 só a partir do ALB"]
        end

        alb -- "HTTP 8000<br/>health check /health" --> task
        ecr[("ECR<br/>tags imutáveis<br/>scan on push")] -- "pull (execution role)" --> task
        sm[("Secrets Manager<br/>DJANGO_SECRET_KEY")] -- "injetado em runtime" --> task
        task -- "stdout/stderr" --> cw["CloudWatch Logs<br/>+ Container Insights"]
        cw --> alarms{{"Alarmes<br/>5xx · sem tasks saudáveis<br/>CPU alta · logs ERROR"}}
        alarms --> sns["SNS"] --> mail([E-mail / Slack])
    end

    gha["GitHub Actions"] -- "OIDC<br/>(role de deploy restrita)" --> ecr & ECS
```

Tudo isso está codificado em [`infra/`](infra/):

| Arquivo | Recursos |
|---|---|
| `network.tf` | Security Groups: ALB aceita 80/443; tasks aceitam **apenas** tráfego do SG do ALB na porta 8000 |
| `alb.tf` | ALB, listener 80 → redirect 301 para 443, listener 443 com ACM e política `ELBSecurityPolicy-TLS13-1-2-2021-06`, target group com health check em `/health` |
| `ecr.tf` | Repositório com tags imutáveis, scan on push, criptografia KMS, lifecycle (mantém 30 imagens) |
| `secrets.tf` | Segredo da `DJANGO_SECRET_KEY` (o valor é gravado fora do Terraform para não ir para o state) |
| `iam.tf` | Execution role, task role (sem permissões), provedor OIDC do GitHub e role de deploy restrita |
| `ecs.tf` | Cluster com Container Insights, task definition endurecida, serviço com circuit breaker + rollback |
| `monitoring.tf` | Log group (30 dias), tópico SNS criptografado e 4 alarmes |

## 6. Como faria o deploy

### Provisionamento (uma vez)

```bash
# 0. Pré-requisitos: conta AWS, domínio, certificado ACM emitido para api.<dominio>,
#    bucket S3 para o state do Terraform (versionado e criptografado).
cd infra
cp terraform.tfvars.example terraform.tfvars        # preencha (arquivo ignorado pelo Git)

terraform init -backend-config="bucket=<bucket-do-state>" \
               -backend-config="key=lacrei/terraform.tfstate" \
               -backend-config="region=us-east-1"
terraform plan -out tfplan                          # revisar o plano no PR
terraform apply tfplan

# 1. Gravar o segredo direto no Secrets Manager (nunca no Git ou no tfvars)
aws secretsmanager put-secret-value --secret-id lacrei-api/django-secret-key \
  --secret-string "$(python -c 'import secrets; print(secrets.token_urlsafe(50))')"

# 2. DNS: CNAME/ALIAS de api.<dominio> → output alb_dns_name
# 3. GitHub: criar o environment "production" com reviewers e cadastrar as
#    variables do output github_actions_variables
```

> O primeiro `apply` cria o serviço apontando para a tag `bootstrap`, que ainda não existe. As tasks só sobem depois do primeiro deploy pelo pipeline (passo seguinte). Isso é esperado.

### Deploy contínuo (todo merge na `main`)

1. PR aprovado e CI verde → merge na `main`.
2. O CI roda de novo na `main`. Se passar, dispara o `deploy.yml` (`workflow_run`), que **espera aprovação manual** no environment `production`.
3. O GitHub emite um token OIDC; a AWS troca esse token por credenciais temporárias (1h) da role `lacrei-api-github-deploy`, que só pode fazer push **neste** repositório ECR e atualizar **este** serviço ECS.
4. A imagem é construída e enviada ao ECR com a tag **igual ao SHA do commit**, com SBOM e provenance.
5. O workflow registra uma nova revisão da Task Definition trocando só a imagem e o `APP_VERSION`, e guarda o ARN da revisão anterior no resumo do job (alvo de rollback).
6. `update-service` faz um **rolling update** (`minimum 100% / maximum 200%`): as tasks novas sobem, passam no health check do ALB e só então as antigas são drenadas (`deregistration_delay = 30s`). Ou seja, sem downtime.
7. O workflow espera `services-stable`, confirma que a revisão em execução é a nova (se o circuit breaker tiver revertido, o job falha) e faz um smoke test em `https://<dominio>/health`.

### Custos (free tier)

ECR, CloudWatch (dentro dos limites), SNS e Secrets Manager (30 dias de trial) cabem no free tier ou custam centavos. **Fargate e ALB não são totalmente gratuitos**: para testar, aplique, valide e destrua tudo logo depois com `terraform destroy`. Uma alternativa mais barata é rodar o mesmo container numa EC2 `t3.micro` com Caddy/Nginx + Let's Encrypt fazendo a terminação TLS.

## 7. Proposta de rollback

O ponto central: **toda imagem é imutável e identificada pelo SHA do commit**, e toda versão implantada é uma **revisão numerada da Task Definition**. Voltar atrás é apontar o serviço para uma revisão anterior. Não precisa de rebuild, nem de `git revert` com urgência, nem de SSH em servidor.

### Nível 1: automático (circuit breaker do ECS)

Já configurado em `infra/ecs.tf` (`deployment_circuit_breaker { rollback = true }`). Se as tasks novas não ficam saudáveis (crash no start, `/health` falhando, segredo ausente), o ECS **para o deploy e volta sozinho** para a última revisão estável. Como as tasks antigas só saem depois que as novas ficam saudáveis, a usuária final não percebe nada.

### Nível 2: manual em 1 clique (`rollback.yml`)

Para quando o deploy "deu certo" tecnicamente, mas há um bug funcional (ex.: aumento de 5xx detectado pelo alarme):

1. GitHub → **Actions → Rollback (AWS ECS) → Run workflow**.
2. Informe a revisão de destino (ex.: `lacrei-api:12`, que aparece no resumo do último deploy) ou deixe vazio para voltar uma revisão. Informe o **motivo** (fica registrado).
3. O workflow pede aprovação do environment `production`, aplica `update-service`, espera estabilizar e testa `/health`.

Pelo console/CLI, caso o GitHub esteja indisponível:

```bash
aws ecs list-task-definitions --family-prefix lacrei-api --sort DESC --max-items 5
aws ecs update-service --cluster lacrei-api --service lacrei-api --task-definition lacrei-api:12
aws ecs wait services-stable --cluster lacrei-api --services lacrei-api
curl -fsS https://api.<dominio>/health
```

### Depois do rollback

1. Confirmar a recuperação: alarmes voltam para `OK`, `/health` responde 200 e o 5xx normaliza no CloudWatch.
2. Abrir um `git revert` do commit problemático na `main`, via PR, para o próximo deploy não reintroduzir o bug.
3. Fazer um post-mortem sem culpados: causa raiz e qual teste ou alarme teria pegado antes.

### Cuidados

- **Migrações de banco** são o que mais quebra rollback. A regra é usar migrações *expand/contract* (compatíveis com a versão N-1): primeiro adiciona coluna e código que tolera os dois esquemas, e só remove o antigo num deploy posterior. Assim, voltar a imagem nunca exige voltar o esquema.
- A janela de rollback é de **30 imagens** (lifecycle do ECR).

### Evolução: Blue/Green

Para um corte de tráfego instantâneo e reversível em segundos, o próximo passo é o **deployment Blue/Green nativo do ECS** (ou CodeDeploy) com dois target groups no ALB: a versão nova (green) recebe tráfego de teste, o tráfego de produção é trocado de uma vez e o blue fica de pé durante um período de *bake*. Rollback vira apenas devolver o listener ao target group blue. Não implementei agora porque o rolling update + circuit breaker já cobre bem uma API sem estado, com metade da complexidade.

## 8. Segurança: checklist aplicado

Legenda: ✅ implementado no código · 📐 arquitetado no Terraform/README (aplicado se houver deploy)

### Segredos e credenciais

- ✅ `.env` no `.gitignore` e no `.dockerignore`; só o `.env.example` com placeholders é versionado
- ✅ Nenhum segredo no código: `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS` e CORS vêm do ambiente
- ✅ A aplicação **não sobe** em produção sem `DJANGO_SECRET_KEY` (fail-safe, coberto por teste)
- ✅ CI usa uma chave de teste aleatória por execução, mascarada nos logs
- ✅ Trivy procura segredos vazados no repositório a cada push (bloqueante)
- 📐 Em runtime, o segredo vem do **AWS Secrets Manager**, injetado pelo ECS (`secrets` da task definition). O valor nunca passa pelo Terraform state nem pelo GitHub
- 📐 **OIDC** GitHub → AWS: nenhuma access key de longa duração existe

### HTTPS / TLS

- ✅ Django: `SECURE_SSL_REDIRECT`, HSTS de 1 ano, cookies `Secure`, `SECURE_PROXY_SSL_HEADER` (confia no `X-Forwarded-Proto` do ALB)
- ✅ `/health` isento do redirect (o health check do ALB fala HTTP interno). Coberto por teste
- 📐 TLS termina no ALB com certificado **ACM** (renovação automática), política só TLS 1.2/1.3, HTTP 80 → 301 HTTPS
- 📐 `drop_invalid_header_fields` no ALB (mitiga request smuggling)

### CORS

- ✅ `django-cors-headers` com `CORS_ALLOWED_ORIGINS` explícito via variável de ambiente. Nunca `CORS_ALLOW_ALL_ORIGINS`
- ✅ Métodos limitados a `GET`/`OPTIONS`; credenciais desligadas por padrão
- ✅ Teste garante que uma origem não listada **não** recebe `Access-Control-Allow-Origin`

### Menor privilégio (IAM e rede)

- 📐 **Task role sem nenhuma permissão** (a API não chama serviços AWS)
- 📐 **Execution role** só lê **um** segredo, só puxa de **um** repositório ECR e só escreve em **um** log group
- 📐 **Role de deploy** só assumível pelo repositório X no environment `production`; push só no ECR do projeto, `UpdateService` só no serviço do projeto, `iam:PassRole` só nas duas roles da task e só para `ecs-tasks.amazonaws.com`
- 📐 `*` apenas onde a AWS não aceita restrição por recurso (`ecr:GetAuthorizationToken`, `ecs:RegisterTaskDefinition`), com comentário no código
- 📐 Rede: só o ALB é público; as tasks só aceitam a porta 8000 vinda do SG do ALB
- ✅ GitHub Actions: `permissions: contents: read` por padrão; `id-token: write` só nos workflows de deploy

### Container hardening

- ✅ `python:3.13-slim` + multi-stage (sem pip cache nem ferramentas de build na imagem final)
- ✅ Usuário não-root com UID fixo (`10001`); o código pertence ao root e é só leitura para a aplicação
- ✅ Compatível com **filesystem somente leitura** (só `/tmp` gravável) e `--cap-drop ALL`, validado no smoke test do CI
- ✅ `apt-get upgrade` no build para pegar patches de segurança da base
- ✅ Sem `pip`/`setuptools` na imagem final: nada pode ser instalado no container em runtime
- ✅ `HEALTHCHECK` no Dockerfile; Gunicorn como PID 1 em forma exec (recebe SIGTERM e faz graceful shutdown)
- ✅ Trivy na imagem: falha o build com CVE crítica/alta corrigível
- 📐 ECR com tags imutáveis, scan on push e criptografia KMS

### Supply chain

- ✅ Dependências Python com versão fixa
- ✅ Actions de terceiros fixadas por SHA
- 📐 SBOM e provenance gerados no push da imagem de produção

### LGPD

- ✅ Logs não registram corpo de requisição, headers nem dados pessoais; o health check não vaza mensagens de erro internas
- 📐 Logs com retenção definida (30 dias) e criptografados em repouso (padrão do CloudWatch)
- ⚠️ Esta API não trata dados pessoais. Numa API real, entrariam ainda: criptografia de banco (RDS + KMS), mascaramento de PII nos logs, controle de acesso por papel e registro de acesso a dados sensíveis

### Riscos aceitos (conscientes)

| Risco | Por que foi aceito | Mitigação futura |
|---|---|---|
| ALB público e SG com `0.0.0.0/0` em 80/443 | É uma API pública | AWS WAF com rate limiting e regras gerenciadas na frente do ALB |
| Egress 443 para a internet nas tasks | VPC padrão sem NAT/endpoints (custo zero) | Subnets privadas + VPC Endpoints (ECR, Secrets Manager, Logs) |
| `assign_public_ip = true` | Sem NAT na VPC padrão; o SG bloqueia toda entrada externa | Subnets privadas |
| Sem HSTS preload | Compromisso difícil de desfazer e vale para o domínio inteiro | Avaliar com o time quando todos os subdomínios estiverem em HTTPS |
| Scan de misconfig do Trivy não bloqueia | Os achados acima são intencionais | Triar e registrar cada exceção no `.trivyignore`, depois tornar bloqueante |

## 9. Observabilidade

### Logs da aplicação

- Toda a configuração de `LOGGING` escreve em **stdout** no formato `chave=valor`, fácil de filtrar:
  ```
  ts=2026-12-18 19:02:11,123 level=WARNING logger=django.request msg="Method Not Allowed: /health"
  ```
- O Gunicorn manda o access log para stdout e o error log para stderr (`--access-logfile - --error-logfile -`).
- `PYTHONUNBUFFERED=1`: os logs aparecem na hora, sem buffer.
- Local: `docker logs -f <container>`. Na AWS: driver `awslogs` → log group `/ecs/lacrei-api` → **CloudWatch Logs Insights**:
  ```
  fields @timestamp, @message
  | filter @message like /level=ERROR/
  | sort @timestamp desc
  ```

### Logs do pipeline

- Cada job e step do GitHub Actions tem log próprio na aba **Actions** (retidos por 90 dias por padrão).
- O Ruff usa `--output-format=github`, então os erros aparecem como **anotações na linha do PR**.
- Relatórios JUnit e de cobertura ficam disponíveis como **artefatos** do job de testes.
- O job Docker imprime os logs do container (`docker logs`) mesmo quando o smoke test falha.
- O deploy escreve um **resumo** (`$GITHUB_STEP_SUMMARY`) com o commit, a revisão nova e a anterior.

### Monitoramento e alertas (bônus, em `infra/monitoring.tf`)

| Alarme | Condição | Ação |
|---|---|---|
| `lacrei-api-5xx` | > 5 respostas 5xx da aplicação em 5 min | SNS |
| `lacrei-api-sem-tasks-saudaveis` | `HealthyHostCount < 1` por 2 min | SNS |
| `lacrei-api-cpu-alta` | CPU média > 80% por 10 min | SNS |
| `lacrei-api-erros-nos-logs` | qualquer linha `level=ERROR` (metric filter) | SNS |

O SNS envia e-mail. Para **Slack**, basta adicionar o AWS Chatbot (Amazon Q Developer in chat applications) ligado ao mesmo tópico, sem mudar código. O Container Insights fica ativo no cluster para CPU, memória e rede por task.

## 10. Diário de bordo

### Erros encontrados e como resolvi

Os itens 1, 2, 3, 7 e 8 aconteceram de fato durante o desenvolvimento. Os itens 4, 5 e 6 foram problemas antecipados ao combinar usuário não-root, FS read-only e ALB, e tratados antes de aparecerem.

| # | Problema | Causa | Solução |
|---|---|---|---|
| 1 | Os testes de settings falharam no Windows com `OSError: [WinError 10106]` | Para isolar o teste, eu rodava o subprocess com um ambiente vazio. No Windows, o Python precisa de `SYSTEMROOT` e outras variáveis para inicializar o módulo de rede | Herdar o ambiente e remover só as variáveis `DJANGO_*` |
| 2 | Cobertura em 82%, abaixo do mínimo de 90% | `manage.py` e `wsgi.py` não eram exercitados | Teste que carrega a aplicação WSGI (a mesma que o Gunicorn usa) e `manage.py` fora da medição (é só o CLI do Django) |
| 3 | `check --deploy` acusou `security.W021` (HSTS preload) | Preload não estava ativo | Decisão consciente de não ativar (ver Riscos aceitos); silenciado de forma explícita e comentada |
| 4 | SQLite não conseguiria criar o arquivo do banco no container | Usuário não-root + FS somente leitura: a pasta `/app` não é gravável | Caminho do banco configurável (`SQLITE_PATH`), apontando para `/tmp` no container, que é um `tmpfs` |
| 5 | O health check do ALB receberia `301` e marcaria as tasks como não saudáveis | `SECURE_SSL_REDIRECT=True` redireciona qualquer requisição HTTP, inclusive a do ALB (que fala HTTP interno) | `SECURE_REDIRECT_EXEMPT` para `/health`, coberto por teste |
| 6 | `python:3.13-slim` não tem `curl` para o `HEALTHCHECK` | Imagem enxuta | Health check em Python puro (`urllib`), sem instalar pacotes extras |
| 7 | Um SHA de action escrito de memória estava errado | A IA sugeriu um SHA antigo (ver seção 11) | Todos os SHAs conferidos com `git ls-remote` nos repositórios oficiais |
| 8 | Na primeira execução do CI, o Trivy reprovou a imagem com 5 CVEs HIGH (`urllib3`, `msgpack`, `setuptools`) | Nenhuma vinha das nossas dependências: eram cópias **embutidas no pip** (no venv e na imagem base). O pip não é usado em runtime, mas estava na imagem | Remover o pip do venv no estágio builder, e pip/setuptools/ensurepip da imagem final. O scan mostrou o valor de ter um gate bloqueante: o problema apareceu antes de qualquer deploy |

### Decisões técnicas

- **pip + requirements fixos em vez de Poetry**: menos uma ferramenta na imagem e no CI. O `pyproject.toml` centraliza a configuração do Ruff, do pytest e do coverage. Para lock com hashes, o próximo passo seria `pip-compile --generate-hashes` ou `uv`.
- **Django 5.2 LTS**: suporte de segurança mais longo, importante para dados de saúde.
- **Gunicorn em vez de `runserver`**: o `runserver` não é feito para produção.
- **ECS Fargate em vez de EC2**: sem servidor para aplicar patch nem SSH para proteger, IAM por task e rollback nativo. Em troca, custa mais que uma `t3.micro`.
- **Rolling + circuit breaker em vez de Blue/Green**: cobre a necessidade de uma API sem estado com menos peças. Blue/Green está documentado como evolução.
- **OIDC em vez de access keys**: credenciais temporárias e restritas ao repositório e ao environment. Não há o que vazar nem rotacionar.
- **Segredo fora do Terraform state**: o Terraform cria só o recipiente; o valor é gravado pela CLI.
- **Deploy dentro do mesmo repositório, mas inativo por padrão**: o `deploy.yml` só roda se `AWS_DEPLOY_ROLE_ARN` estiver configurado. O repositório funciona sem conta AWS.
- **`/health` checando o banco**: um health check que só responde "ok" sem testar dependências esconde falhas. Retorna 503 para o ALB tirar a task de rotação.

### Melhorias futuras

1. Subnets privadas + VPC Endpoints; AWS WAF na frente do ALB.
2. Ambiente de **staging** com deploy automático, e produção promovendo a mesma imagem (mesmo digest).
3. **Assinatura de imagem** (cosign/Sigstore) e verificação antes do deploy.
4. Lock de dependências com hashes (`uv` / `pip-compile --generate-hashes`) e Dependabot/Renovate.
5. Logs em **JSON estruturado** com `request_id` para correlação e mascaramento automático de PII.
6. Métricas de aplicação (latência p95/p99 por rota) e tracing com OpenTelemetry.
7. Blue/Green nativo do ECS com testes no tráfego green antes da troca.
8. Upload dos resultados do Trivy como SARIF para a aba *Security* do GitHub.
9. Migrar a `DJANGO_SECRET_KEY` para rotação automática no Secrets Manager.
10. Banco gerenciado (RDS PostgreSQL com criptografia KMS e backup) quando houver dados reais.

## 11. Uso de IA e refatoração

Usei o **Claude (Anthropic)**, via Claude Code, como par de programação para acelerar a escrita do boilerplate (settings, Dockerfile, workflows, Terraform) e a primeira versão deste README. Todo o código foi executado e validado localmente: `ruff check`, `ruff format --check`, `pytest` (12 testes, ~96% de cobertura), `manage.py check --deploy` e `terraform validate`.

**Falhas e limitações que a IA gerou, e como corrigi:**

| Área | O que veio errado ou incompleto | Refatoração |
|---|---|---|
| CI/CD | Um SHA do `actions/upload-artifact` sugerido de memória correspondia a uma versão antiga | Conferi todos os SHAs com `git ls-remote` nos repositórios oficiais antes de usar |
| CI/CD | A primeira versão do scan do Trivy bloqueava o pipeline também por misconfig de Terraform, o que quebraria o CI por decisões intencionais (ALB público) | Separei o scan: segredos e CVEs bloqueiam; misconfig vira relatório, com os riscos aceitos documentados |
| Testes | O teste de settings rodava o subprocess com ambiente vazio, o que quebra o Python no Windows | Passei a herdar o ambiente e remover só as variáveis `DJANGO_*` |
| Segurança | O `check --deploy` acusou HSTS preload; o caminho fácil seria só ligar a opção | Avaliei o impacto (afeta o domínio inteiro e é difícil de reverter) e decidi não ativar, documentando o motivo |
| Containerização | O banco SQLite no diretório do app não funcionaria com usuário não-root e FS read-only | Caminho configurável apontando para `/tmp` |

**Cuidados com LGPD no uso de IA:** nenhum segredo, token, credencial ou dado pessoal real foi colocado nos prompts. Todos os valores no repositório são placeholders (`example.com`, `000000000000`), e a única chave usada nos testes é gerada aleatoriamente em cada execução.
