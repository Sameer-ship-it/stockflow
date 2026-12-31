# Temporary StockFlow AWS deployment plan

This plan prepares the backend for a temporary seven-day deployment. It does not authorize or perform an AWS deployment. The stack uses Lambda, API Gateway HTTP API, private RDS PostgreSQL, and an hourly EventBridge invocation. S3 import stays disabled unless explicitly enabled.

## Architecture and code behavior

- API Gateway uses the `$default` stage and invokes the existing FastAPI app through Mangum. The API URL has no stage prefix. Swagger UI is at `/docs` and OpenAPI JSON at `/openapi.json`.
- API routes use a generated high-entropy bearer token stored in a separate Secrets Manager secret. FastAPI exposes HTTP Bearer auth in OpenAPI, so Swagger UI's Authorize button and Postman's Bearer Token mode work without AWS SigV4. `/api/v1/*` routes, including health, require the token in AWS. Local development remains unauthenticated by default. The docs and OpenAPI schema are public.
- The API, hourly reorder function, and one-time bootstrap function share two private subnets in separate Availability Zones. Lambda can reach only RDS on TCP 5432 and the Secrets Manager interface endpoint on TCP 443. There is no NAT Gateway.
- RDS uses PostgreSQL 16, `db.t4g.micro`, 20 GB gp3, single-AZ, encryption at rest, and `PubliclyAccessible: false`. RDS manages the master password. A generated application password is stored separately, and a temporary bootstrap Lambda creates the application database role. The API and reorder roles cannot read the RDS master secret.
- SQLAlchemy uses a one-connection pool per execution environment, `pool_pre_ping`, and PostgreSQL TLS certificate verification (`sslmode=verify-full`). The Lambda package includes the Amazon-trusted CA bundle through certifi.
- The current project has no Alembic migration set. Initial empty-database setup uses the existing SQLAlchemy `create_all()` path once through the reorder Lambda after bootstrapping. This is suitable only for the temporary demo, not future schema migrations.
- The existing `GET /api/v1/health`, `GET /api/v1/products`, and `POST /api/v1/products` routes remain. Health is static; `/products` verifies the RDS path.

## VPC layout

The template defaults to previously inspected VPC `vpc-0c3e14ffdb75ed317` and proposed private ranges `172.31.48.0/20` in `ap-south-1a` and `172.31.64.0/20` in `ap-south-1b`. The template creates private subnets, a route table with only the automatic VPC-local route, a two-subnet DB subnet group, three security groups, and a two-AZ Secrets Manager interface endpoint with private DNS.

RDS ingress is TCP 5432 from the Lambda security group only. Lambda egress is TCP 5432 to the RDS security group and TCP 443 to the endpoint security group. No public inbound rule is used. When optional S3 imports are enabled, the template conditionally adds a no-hourly-charge S3 gateway endpoint to the private route table.

## Build, validate, and deploy

The backend package contains only `app/`, required Lambda handlers, and Linux Python 3.12 x86-64 dependencies. Do not package `.env`, dashboard/UI files, tests, or local database files. The package script normally downloads Linux wheels from PyPI. In an offline environment, it can reuse the previously prepared Lambda ZIP as a dependency source without copying its old app or handlers:

~~~powershell
$repo = 'C:\Users\shima\Documents\Codex\2026-12-10\stockflow'
$dependencyArchive = 'C:\Users\shima\Documents\Codex\2026-12-19\continue-my-existing-stockflow-aws-deployment\outputs\stockflow-backend-python312-x86_64.zip'
Set-Location $repo
.venv\Scripts\python.exe aws\prepare_backend.py --dependency-archive $dependencyArchive
sam validate --lint --template-file aws\template.yaml
~~~

After installing SAM CLI if it is unavailable, review the SAM change set and deploy only after explicit deployment approval:

~~~powershell
$awsProfile = 'stockflow'
$awsRegion = 'ap-south-1'
$stackName = 'stockflow-7d'
sam deploy --template-file aws\template.yaml --stack-name $stackName --region $awsRegion --profile $awsProfile --capabilities CAPABILITY_IAM --resolve-s3 --parameter-overrides EnableBootstrap=true EnableHourlySchedule=false EnableS3Import=false --confirm-changeset
~~~

No database password or bearer token is passed as a deployment parameter. Secrets Manager generates them.

Preparation validation status: all 18 repository tests pass; Python compile checks pass; the SAM YAML parses and static invariants pass; and a 62.9 MiB backend-only Linux dependency package is staged under `.aws-sam/backend-source`. SAM CLI is not installed in this workspace, so `sam validate --lint` has not run. The online package-index build path also could not resolve `pypi.org`; the staged package reused the prior Linux ZIP dependency set. No AWS stack was deployed.

The deployment principal needs CloudFormation change-set/stack operations, S3 artifact upload/read/delete, Lambda and EventBridge create/update/delete/invoke, API Gateway v2 operations, EC2 VPC/subnet/route/security-group/interface-endpoint operations, RDS subnet-group/instance operations, Secrets Manager create/read/delete, CloudWatch Logs operations, and IAM role/policy creation plus `iam:PassRole`. The template creates separate Lambda execution roles with `AWSLambdaVPCAccessExecutionRole`, `AWSLambdaBasicExecutionRole`, and narrowly scoped `secretsmanager:GetSecretValue`. No existing IAM policy is modified by preparing this template. If a deployment is later blocked, inspect CloudFormation stack Events for the exact denied API action. Do not change IAM policies as part of this plan.

## Remaining AWS Console steps after deployment

1. In **CloudFormation → Stacks → stockflow-7d → Outputs**, record `ApiUrl`, `ApiTokenSecretArn`, `BootstrapFunctionName`, and `ReorderFunctionName`.
2. In **RDS → Databases**, wait for the DB to show **Available**. Confirm PostgreSQL 16, private access, the expected VPC/subnets, deletion protection off, and one-day backup retention.
3. In **Lambda → Functions**, select the output `BootstrapFunctionName`, create a `{}` test event, and invoke it once. Confirm it returns `status: ready`. It does not return credentials.
4. Invoke the output `ReorderFunctionName` once with `{}`. This creates the initial tables as the application user. Confirm the invocation succeeds.
5. In **Secrets Manager**, open the output `ApiTokenSecretArn`, choose **Retrieve secret value**, and copy the token privately. Open `${ApiUrl}/docs`, choose **Authorize**, and enter the token. In Postman, choose **Bearer Token** under Authorization. Do not paste the token into a URL, logs, or a shared collection.
6. Call `GET ${ApiUrl}/api/v1/health` and `GET ${ApiUrl}/api/v1/products`. The latter is the database connectivity check.
7. After those checks succeed, run the stack update below. It deletes the bootstrap Lambda and role, and enables the hourly rule:

~~~powershell
sam deploy --template-file aws\template.yaml --stack-name stockflow-7d --region ap-south-1 --profile stockflow --capabilities CAPABILITY_IAM --resolve-s3 --parameter-overrides EnableBootstrap=false EnableHourlySchedule=true EnableS3Import=false --confirm-changeset
~~~

Before deployment, use **CloudFormation → Stacks** to search for `stockflow-7d`, **RDS → Databases** to search for `stockflow-7d-db`, and **Secrets Manager** to search for `stockflow-7d/`. If any exist outside the intended stack, stop and adapt/import them rather than creating replacements. Then use **VPC → Your VPCs / Subnets** in `ap-south-1` to confirm the VPC ID, CIDR, Availability Zones, and that both proposed subnet ranges are unused. For a non-root deployer, use **IAM → Users/Roles → Permissions** and **IAM → Policy Simulator** with the actual role/user and the deployment actions above. The current CLI identity was previously identified as root, which the Policy Simulator cannot evaluate. If a deployment later fails, use **CloudFormation → Stacks → stockflow-7d → Events**, select the failed logical resource, and record the exact status reason/API action. No policy attachment is included in these steps.

## Seven-day cost estimate

Gross estimate in USD for 168 hours, 100,000 HTTP API requests, 512 MB Lambda memory, 200 ms average API execution, about 1 KB of Lambda logs per request, 168 one-second scheduled runs, 20 GB database storage, three secrets, and a two-AZ Secrets Manager endpoint:

| Service | Seven-day estimate |
|---|---:|
| RDS `db.t4g.micro` compute | $3.53 |
| RDS gp3 storage, 20 GB | $0.60 |
| Three Secrets Manager secrets (RDS master, app DB, API token) | $0.28 |
| Secrets Manager interface endpoint in two AZs | $4.37 |
| Lambda requests and compute | $0.19 |
| API Gateway HTTP API | $0.10 |
| CloudWatch Lambda log ingestion and seven-day storage | $0.07 |
| S3 deployment artifact | <$0.01 |
| Secret reads and endpoint data processing | <$0.01 |
| VPC, subnets, route table, security groups, DB subnet group | $0.00 |
| **Estimated total** | **About $9.15** |

The $9.15 estimate corrects the earlier $9.05 figure for the additional API bearer-token secret. At one million requests, use approximately **$12.32**, assuming log volume grows to about 1 GB and Lambda duration remains 200 ms. Actual request, runtime, log, and endpoint data volumes change the total. API Gateway access logs and RDS log exports are not enabled or included. Explicit CloudWatch log groups retain seven days and are deleted with the stack.

The one-day RDS automated backup is assumed to fit within the account's regional RDS backup allowance, which is based on total provisioned database storage. Current account-wide RDS snapshot usage could not be confirmed in this environment. No final/manual snapshot is planned, and automated backups are deleted with the DB. Taxes, credits, excess backup storage, large data transfer, and unexpected T-series CPU credit usage are excluded.

## Seven-day cleanup

Export any data to keep before cleanup. The template marks the standalone RDS instance `DeletionPolicy: Delete` and `UpdateReplacePolicy: Delete`, sets `DeletionProtection: false`, and sets `DeleteAutomatedBackups: true`. It creates no final snapshot. Manual snapshots created outside this template are independent and must be removed separately.

~~~powershell
sam delete --stack-name stockflow-7d --region ap-south-1 --profile stockflow
~~~

In the Console, verify the CloudFormation stack is deleted, the RDS instance and automated backups are gone, there are no retained snapshots, the Secrets Manager endpoint and temporary subnets/security groups are gone, and the temporary secrets/log groups are deleted. If S3 imports were enabled, empty the inventory bucket first. Delete the SAM artifact bucket only if it is empty and dedicated to this deployment. RDS charges continue while deletion is in progress.
