param([string]$KnowledgeSource)
$ErrorActionPreference = 'Stop'
& (Join-Path $PSScriptRoot 'setup.ps1') -KnowledgeSource $KnowledgeSource
& (Join-Path $PSScriptRoot 'agent-service\.venv\Scripts\python.exe') (Join-Path $PSScriptRoot 'scripts\dev.py')
