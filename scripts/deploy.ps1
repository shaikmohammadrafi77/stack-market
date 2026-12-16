# PowerShell deploy helper (placeholder - fill in after Terraform/ECR are wired)
# Expected flow:
# 1. aws ecr get-login-password ... | docker login ...
# 2. docker build/push backend & frontend images
# 3. terraform -chdir=infra/terraform init/plan/apply
# 4. force new ECS deployment

param(
  [string]$AwsRegion = "ap-south-1",
  [string]$S3Bucket = "stockmarket01"
)

Write-Host "Deploy helper scaffold"
Write-Host "AWS_REGION=$AwsRegion"
Write-Host "S3_BUCKET=$S3Bucket"
Write-Host "Next: wire Terraform modules (s3/rds/ecs/iam/scheduler) and ECR push commands."
