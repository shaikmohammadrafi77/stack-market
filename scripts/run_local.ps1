param(
  [string]$EnvFile = ".env"
)

if (!(Test-Path $EnvFile)) {
  Copy-Item ".env.example" $EnvFile
  Write-Host "Created $EnvFile from .env.example. Please review values (AWS/RDS) before running."
}

Write-Host "Starting local stack (db + backend + frontend)..."
docker compose --env-file $EnvFile up --build
