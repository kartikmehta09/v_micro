# Post-deploy hook for API service (Windows variant of post-deploy-api.sh)
# azd runs this file with PowerShell (pwsh) on Windows; see the `postdeploy` hook of the
# `api` service in azure.yaml. Keep the behavior identical to post-deploy-api.sh.
$ErrorActionPreference = 'Stop'

$separator = '=' * 50

Write-Host $separator
Write-Host 'ContentFlow API - Post-Deploy Hook'
Write-Host $separator

# [char]0x2713 is the check mark used by the sh script; written as a code point so the
# file stays ASCII and does not depend on its encoding.
Write-Host ("{0} API service deployed successfully" -f [char]0x2713)

# Optional: Run any API-specific post-deployment tasks here
# For example: database migrations, seed data, etc.

Write-Host $separator
