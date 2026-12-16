param(
  [string]$Ticker = "AAPL",
  [string]$OutDir = "ml/artifacts"
)

$ErrorActionPreference = "Stop"
Write-Host "Training model for $Ticker ..."
python -m ml.src.train --ticker $Ticker --out-dir $OutDir
Write-Host "Evaluating..."
python -m ml.src.evaluate --model-path "$OutDir/model.joblib" --ticker $Ticker
Write-Host "Backtesting..."
python -m ml.src.backtest --model-path "$OutDir/model.joblib" --ticker $Ticker
