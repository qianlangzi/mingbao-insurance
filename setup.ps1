param([switch]$MigrateLegacy, [string]$KnowledgeSource)
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    $source = Join-Path $PSScriptRoot '3.业务员出单知识库.xlsx'
    if ($KnowledgeSource) {
        $source = (Resolve-Path -LiteralPath $KnowledgeSource).Path
    }
    python scripts/bootstrap.py
    if ($LASTEXITCODE -ne 0) { throw '基础配置初始化失败' }
    docker compose -f deploy/compose.yml --env-file deploy/.env up -d --wait --wait-timeout 180
    if ($LASTEXITCODE -ne 0) { throw '基础设施启动失败，请检查 Docker Desktop 和 compose 日志' }
    Push-Location agent-service
    try {
        if (-not (Test-Path -LiteralPath '.env')) { Copy-Item -LiteralPath '.env.example' -Destination '.env' }
        uv sync --extra dev
        if ($LASTEXITCODE -ne 0) { throw '后端依赖安装失败' }
        & .\.venv\Scripts\python.exe -m alembic upgrade head
        if ($LASTEXITCODE -ne 0) { throw '数据库迁移失败' }
        & .\.venv\Scripts\python.exe -m scripts.check_models
        if ($LASTEXITCODE -ne 0) { throw '模型服务不可用；请检查 agent-service/.env 中的地址、密钥与维度' }
        if (Test-Path -LiteralPath $source -PathType Leaf) {
            & .\.venv\Scripts\python.exe -m scripts.index_knowledge --source $source
            if ($LASTEXITCODE -ne 0) { throw '知识库导入失败' }
        } else {
            Write-Host '知识导入需要通过 -KnowledgeSource 指定业务资料。作品集使用 python scripts/portfolio.py up。'
        }
        if ($MigrateLegacy) {
            & .\.venv\Scripts\python.exe -m scripts.migrate_sqlite
            if ($LASTEXITCODE -ne 0) { throw '旧数据导入失败，原文件仍保留' }
        }
    } finally { Pop-Location }
    Push-Location frontend
    try {
        if (-not (Test-Path -LiteralPath 'node_modules')) {
            npm ci --no-audit --no-fund
            if ($LASTEXITCODE -ne 0) { throw '前端依赖安装失败' }
        }
    } finally { Pop-Location }
} finally { Pop-Location }
