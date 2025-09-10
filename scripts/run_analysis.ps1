param(
    [string]$Pdf = "..\ITN Solicitation Document.PDF",
    [string]$Out = "..\rfp_analysis"
)

# Ensure venv exists; if not, set it up
if (-Not (Test-Path -Path "venv")) {
    Write-Host "Virtual environment not found. Running setup_env.ps1..."
    .\setup_env.ps1
} else {
    # Activate venv
    .\venv\Scripts\Activate.ps1
}

# Run analyzer with parameters
$python = "python"
$script = "enhanced_analysis.py"

$cmd = @()
$cmd += $script
if ($Pdf) { $cmd += "--pdf"; $cmd += $Pdf }
if ($Out) { $cmd += "--out"; $cmd += $Out }

Write-Host "Running: python $($cmd -join ' ')"
& $python $cmd

if ($LASTEXITCODE -ne 0) {
    Write-Host "Analyzer exited with code $LASTEXITCODE" -ForegroundColor Red
    exit $LASTEXITCODE
}

Write-Host "Analysis complete. Outputs are in: $Out" -ForegroundColor Green
