# AWS Deployment Notes

The repository contains functional Lambda entry points in `aws/` and a SAM template in `aws/template.yaml`. They are not deployed automatically.

## Required configuration

- A PostgreSQL database reachable from Lambda.
- `STOCKFLOW_DATABASE_URL` supplied through a secrets mechanism or SAM parameter.
- VPC subnets and security groups when the database is private.
- Optional `EnableS3Import=true` when deploying the SAM stack, which creates the import bucket and wires it to `S3ImportFunction` for automatic CSV/JSON processing.

## Deployment outline

1. Run the test suite locally.
2. Package with `sam build`.
3. Review the generated change set and cost/security configuration.
4. Deploy only after selecting an AWS account, region, database, network configuration, and S3 import bucket.

The EventBridge handler runs the same reorder service as `POST /api/v1/replenishment/run`; the S3 handler reads a CSV/JSON object and calls the same import service as the REST endpoint. Lambda logs are written with structured fields for CloudWatch.
