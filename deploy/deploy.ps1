<#
.SYNOPSIS
    一键发版：本地构建 → 打包 → 上传 → 远程落盘重启 → 冒烟。

.DESCRIPTION
    Aragon Trading Kanban 生产部署到 47.82.166.177 / aragontrading.online。

    两个要点决定了脚本长这样：
      1. NEXT_PUBLIC_API_BASE 是**构建期内联**的 —— 必须在本机带正确值构建，
         否则浏览器包里还是 http://127.0.0.1:8000，线上接口全红。
      2. 服务器 2 vCPU / 3.4 GiB，next build 会 OOM —— 所以前端在本机构建，
         只上传 standalone 产物。

.PARAMETER SkipBuild      复用本机已有的 web/.next/standalone（不重新构建）
.PARAMETER SkipWeb        只发后端
.PARAMETER SkipSrc        只发前端产物
.PARAMETER EnvCheckFile   只做「发版前配置闸门」的离线自检：对这个本地 .env 文件跑
                          同一套判据（REPORT_DEPTH_LEVEL=2 / QUANT_ENABLED=1），
                          打印逐项结论后退出。不连 SSH、不构建、不碰生产。
.PARAMETER Wait           remote 跑完后等待秒数再冒烟（默认 0）

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\deploy\deploy.ps1

.EXAMPLE
    .\deploy\deploy.ps1 -SkipWeb          # 只更后端

.EXAMPLE
    .\deploy\deploy.ps1 -EnvCheckFile .\.env.example   # 只验配置闸门（离线）
#>
[CmdletBinding()]
param(
    [switch]$SkipBuild,
    [switch]$SkipWeb,
    [switch]$SkipSrc,
    [string]$KeyPath = (Join-Path $env:USERPROFILE '.ssh\inkclaw.pem'),
    [string]$SshHost = 'root@47.82.166.177',
    [string]$Domain  = 'aragontrading.online',
    [string]$EnvCheckFile = '',
    [int]$Wait = 0
)

$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)

function Step($msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }
function Ok($msg)   { Write-Host "    $msg" -ForegroundColor Green }
function Warn($msg) { Write-Host "    $msg" -ForegroundColor Yellow }

# ── 发版前配置闸门（12 章报告的运行期前提）──────────────────────────────────
# 本轮把「研报深度档位」与「量化/资讯总闸」定为生产必须显式打开的开关：
#   * REPORT_DEPTH_LEVEL=2  —— 机构级 12 章（1 = 八章，0 = 五章）；
#   * QUANT_ENABLED=1       —— 八章总闸，=0 会连资讯一起关掉并退回五章。
# 这两个默认值恰好也是 2 / 1，所以「.env 里没写」在生产上看起来一样 —— 但也意味着
# 一次误写（`REPORT_DEPTH_LEVEL=1` 或 `QUANT_ENABLED=0` 紧急回退后忘了改回来）会
# 静默把 12 章退回五章，而发版脚本此前完全不会察觉。所以这里判的是「.env 里
# 显式等于目标值」：缺失、写错、被注释掉 ⇒ 显式中止发版，并打印改哪个文件。
#
# 读的是**生产上的 .env**（/opt/aragon-trading/.env 与 api/.env），不是本机 .env：
# 生效的是服务器上的那份。两个文件都读、后者覆盖前者，与 pydantic-settings 的
# env_file=(REPO_DIR/.env, API_DIR/.env) 顺序一致；systemd 单元没有 Environment=
# 覆盖这两项（单元里只写 TRUST_PROXY / COOKIE_SECURE / AUTH_MODE），所以 .env 即真源。
$RequiredEnv = [ordered]@{ 'REPORT_DEPTH_LEVEL' = '2'; 'QUANT_ENABLED' = '1' }

# 从 .env 文本行里取某个键的**最后一次**赋值（支持注释、空行、`export KEY=`、引号）。
function Get-DotEnvValue {
    param([string[]]$Lines, [string]$Key)
    $found = $null
    foreach ($line in $Lines) {
        $trim = "$line".Trim()
        if ($trim -eq '' -or $trim.StartsWith('#')) { continue }
        if ($trim.StartsWith('export ')) { $trim = $trim.Substring(7).TrimStart() }
        $eq = $trim.IndexOf('=')
        if ($eq -lt 1) { continue }
        if ($trim.Substring(0, $eq).Trim() -ne $Key) { continue }
        $value = $trim.Substring($eq + 1).Trim()
        if ($value.Length -ge 2 -and (($value.StartsWith('"') -and $value.EndsWith('"')) -or
                                      ($value.StartsWith("'") -and $value.EndsWith("'")))) {
            $value = $value.Substring(1, $value.Length - 2)
        }
        $found = $value
    }
    return $found
}

# 逐项断言并打印结论；任一项不满足就抛（throw 在 $ErrorActionPreference='Stop'
# 下是终止性的，脚本不会再往下打包/上传任何东西）。
function Assert-RequiredDotEnv {
    param([string[]]$Lines, [string]$Source)
    $problems = @()
    foreach ($key in $RequiredEnv.Keys) {
        $want = $RequiredEnv[$key]
        $got = Get-DotEnvValue -Lines $Lines -Key $key
        if ([string]::IsNullOrEmpty($got)) {
            $problems += "$key 缺失（需要显式写 $key=$want）"
            Warn "✗ $key 缺失（需要显式写 $key=$want）"
        } elseif ("$got" -ne "$want") {
            $problems += "$key=$got（需要 $key=$want）"
            Warn "✗ $key=$got（需要 $key=$want）"
        } else {
            Ok "$key=$got"
        }
    }
    if ($problems.Count -gt 0) {
        throw ("$Source 不满足发版前配置闸门：$($problems -join '；')。发版已显式中止 —— " +
               "在服务器上把这两项改成 REPORT_DEPTH_LEVEL=2 与 QUANT_ENABLED=1，重启 API 后重跑本脚本。")
    }
}

# 离线自检：对本地一份 .env 跑同一套判据（不连 SSH、不构建、不碰生产）。
if ($EnvCheckFile) {
    Step "离线配置闸门自检（$EnvCheckFile）"
    if (-not (Test-Path $EnvCheckFile)) { throw "找不到文件: $EnvCheckFile" }
    $lines = @(Get-Content -Path $EnvCheckFile -Encoding UTF8)
    try {
        Assert-RequiredDotEnv -Lines $lines -Source $EnvCheckFile
        Step '通过'
        Ok '配置闸门自检通过（REPORT_DEPTH_LEVEL=2 / QUANT_ENABLED=1 均在）'
        exit 0
    } catch {
        Write-Host "    $($_.Exception.Message)" -ForegroundColor Red
        exit 1
    }
}

if (-not (Test-Path $KeyPath)) { throw "SSH 私钥不存在: $KeyPath" }
$sshOpts = @('-i', $KeyPath, '-o', 'IdentitiesOnly=yes', '-o', 'ConnectTimeout=20')
$tmp = $env:TEMP

# ── 0. 连通性 ───────────────────────────────────────────────────────────────
Step '检查 SSH 连通性'
& ssh @sshOpts $SshHost 'echo SSH_OK; hostname; df -h / | tail -1'
if ($LASTEXITCODE -ne 0) { throw "SSH 连接失败 ($SshHost)" }
Ok 'SSH ok'

# ── 0.5 生产 .env 配置闸门（判据在前面的 Assert-RequiredDotEnv）──────────────
# 在**打包/上传之前**就断言：不满足时脚本立刻终止，等于这一次发版什么都没发生。
# 读的是生产机器上的两份 .env（仓库根一份、api/ 一份），不是本机 .env。
Step '发版前配置闸门：生产 .env（REPORT_DEPTH_LEVEL=2 / QUANT_ENABLED=1）'
# PowerShell 5.1 在 $ErrorActionPreference='Stop' 下会把原生命令写到 stderr 的**任何**
# 一行当成终止性错误（即使已经 2>$null）：ssh 的一句 host key 警告就会在这里炸成
# RemoteException，绕过下面那句「无法确认配置闸门，发版中止」的说明。这一段临时降回
# Continue，只认退出码决定要不要中止；上面的判据才是闸门本身。
$prevEap = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
try {
    $remoteEnvText = (& ssh @sshOpts $SshHost 'cat /opt/aragon-trading/.env /opt/aragon-trading/api/.env 2>/dev/null || true' 2>$null)
    $envReadExit = $LASTEXITCODE
} finally {
    $ErrorActionPreference = $prevEap
}
if ($envReadExit -ne 0) { throw '读取生产 .env 失败（ssh 返回非零）—— 无法确认配置闸门，发版中止' }
$remoteEnvLines = @($remoteEnvText | ForEach-Object { "$_" })
Assert-RequiredDotEnv -Lines $remoteEnvLines -Source '生产 /opt/aragon-trading/.env'
Ok '配置闸门通过：REPORT_DEPTH_LEVEL=2 且 QUANT_ENABLED=1'

# ── 1. 源码包 ───────────────────────────────────────────────────────────────
if (-not $SkipSrc) {
    Step '打包源码（排除 node_modules / .venv / .next / .git）'
    $srcTar = Join-Path $tmp 'aragon-src.tar.gz'
    if (Test-Path $srcTar) { Remove-Item $srcTar -Force }
    $excludes = @(
        '--exclude=node_modules', '--exclude=.venv', '--exclude=.next', '--exclude=.git',
        '--exclude=.agentmesh', '--exclude=test-results', '--exclude=playwright-report',
        '--exclude=__pycache__', '--exclude=.pytest_cache', '--exclude=.ruff_cache',
        '--exclude=*.pyc', '--exclude=tsconfig.tsbuildinfo', '--exclude=.run',
        '--exclude=coverage', '--exclude=web-dist', '--exclude=.backups',
        '--exclude=.deploy-backups',
        # ★ 运行态数据绝不能进源码包：api/data 是本机开发库，打进去会把生产库**覆盖**。
        #   （实测踩过：一次发版把生产 2 次真实生成换成了本机 18 条 run。）
        #   api/workspace 是生成快照与审计日志，同理只属于那一台机器。
        '--exclude=api/data', '--exclude=api/workspace',
        '--exclude=.env', '--exclude=api/.env',
        '--exclude=api/.venv', '--exclude=web-dist', '--exclude=.aragon-home',
        # ★ 本地调试残留绝不能被推上生产：tar 不读 .gitignore，仓库根的
        #   pytest-*.log / tst1_*.log 这类一次性日志曾被整包发到
        #   /opt/aragon-trading/ 下（生产目录里出现 23 个 .log 与 0 字节垃圾）。
        #   排除在后端打包这一层做，而不是依赖「谁记得先清干净工作区」。
        '--exclude=*.log', '--exclude=tst1_*'
    )
    & tar -czf $srcTar @excludes .
    if ($LASTEXITCODE -ne 0) { throw '打包源码失败' }
    $mb = [math]::Round((Get-Item $srcTar).Length / 1MB, 2)
    Ok "aragon-src.tar.gz ($mb MB)"
}

# ── 2. 前端构建 + 产物包 ────────────────────────────────────────────────────
if (-not $SkipWeb) {
    if (-not $SkipBuild) {
        Step "构建前端 (NEXT_PUBLIC_API_BASE=https://$Domain)"
        # 必须清空 .next：Next 会把上一轮的 hashed chunk 留在 static/chunks 里，
        # 而 app-build-manifest 仍可能引用它 —— 于是产物里混进**上一次构建**的代码。
        # 实测踩到：首轮构建没带 NEXT_PUBLIC_API_BASE，清了 .next 之前那条
        # `127.0.0.1:8000` 的旧 chunk 一直跟着产物走。
        if (Test-Path 'web\.next') { Remove-Item 'web\.next' -Recurse -Force }
        Push-Location web
        try {
            $env:NEXT_PUBLIC_API_BASE = "https://$Domain"
            $env:NEXT_TELEMETRY_DISABLED = '1'
            # 必须走 npm.cmd，不能用 `& npm`：Node 装的 npm.ps1 在 "-Command" 分支里
            # 用 `$MyInvocation.Statement.Substring(InvocationName.Length)` 截参数，
            # 配 `& npm run build` 会截成 `pm run build`，报 “Unknown command: pm”。
            $npmExe = (Get-Command npm.cmd -ErrorAction SilentlyContinue).Source
            if (-not $npmExe) { $npmExe = 'npm.cmd' }
            & $npmExe run build
            if ($LASTEXITCODE -ne 0) { throw 'next build 失败' }
        } finally {
            Remove-Item Env:\NEXT_PUBLIC_API_BASE -ErrorAction SilentlyContinue
            Remove-Item Env:\NEXT_TELEMETRY_DISABLED -ErrorAction SilentlyContinue
            Pop-Location
        }
        Ok 'build ok (clean)'
    }

    Step '组装 standalone 产物（补 .next/static 与 public）'
    $standalone = 'web\.next\standalone'
    if (-not (Test-Path (Join-Path $standalone 'server.js'))) {
        throw "缺少 $standalone\server.js —— 先跑一次 npm run build"
    }
    $stage = Join-Path $tmp 'webdist'
    if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $stage | Out-Null
    Copy-Item -Recurse -Force (Join-Path $standalone '*') $stage
    New-Item -ItemType Directory -Force -Path (Join-Path $stage '.next\static') | Out-Null
    Copy-Item -Recurse -Force 'web\.next\static\*' (Join-Path $stage '.next\static')
    if (Test-Path 'web\public') { Copy-Item -Recurse -Force 'web\public' $stage }

    # 关键校验：烘焙进去的必须是公网 origin，不能是回环地址
    $leak = Select-String -Path (Join-Path $stage '.next\static\chunks\*.js') `
                          -Pattern '127\.0\.0\.1:8000|localhost:8000' -List -ErrorAction SilentlyContinue
    if ($leak) {
        Warn "产物里出现回环 API 地址，重新构建把：`n      $($leak[0].Path)"
        throw 'NEXT_PUBLIC_API_BASE 未生效'
    }
    $pubHit = Select-String -Path (Join-Path $stage '.next\static\chunks\*.js') `
                            -Pattern ([regex]::Escape($Domain)) -List -ErrorAction SilentlyContinue
    if (-not $pubHit) {
        Warn "产物里没找到 $Domain —— 构建可能没带 NEXT_PUBLIC_API_BASE"
        throw 'NEXT_PUBLIC_API_BASE 未内联'
    }
    Ok "烘焙校验通过: $Domain 已内联，无回环地址"

    $webTar = Join-Path $tmp 'aragon-web.tar.gz'
    if (Test-Path $webTar) { Remove-Item $webTar -Force }
    Push-Location $stage
    try { & tar -czf $webTar . } finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { throw '打包前端产物失败' }
    Ok ("aragon-web.tar.gz ({0} MB)" -f [math]::Round((Get-Item $webTar).Length / 1MB, 2))
}

# ── 3. 上传 ─────────────────────────────────────────────────────────────────
Step '上传到 /root/deploy-tmp'
& ssh @sshOpts $SshHost 'mkdir -p /root/deploy-tmp'
if (-not $SkipSrc) {
    & scp -i $KeyPath -o IdentitiesOnly=yes (Join-Path $tmp 'aragon-src.tar.gz') "${SshHost}:/root/deploy-tmp/aragon-src.tar.gz"
    if ($LASTEXITCODE -ne 0) { throw '上传源码包失败' }
    Ok 'src uploaded'
}
if (-not $SkipWeb) {
    & scp -i $KeyPath -o IdentitiesOnly=yes (Join-Path $tmp 'aragon-web.tar.gz') "${SshHost}:/root/deploy-tmp/aragon-web.tar.gz"
    if ($LASTEXITCODE -ne 0) { throw '上传前端包失败' }
    Ok 'web uploaded'
}

# ── 4. 远程落盘 ─────────────────────────────────────────────────────────────
Step '远程执行 ops/deploy.sh'
# ★ 上传**本次提交里的** deploy.sh 并执行它，而不是 `/opt/aragon-trading/ops/deploy.sh`。
#   服务器上那份是上一次部署留下的（首次是手工放的），于是"新脚本支持新旗标、而跑的
#   是旧脚本"会让整次发版在 `未知参数: --commit=…` 上失败 —— 实测踩过，而且本地
#   tarball 那时已经上传完了。deploy.sh 自己会把这一份装到 $DIR/ops/ 供下次使用。
$localOps = 'deploy\ops\deploy.sh'
if (-not (Test-Path $localOps)) { throw "缺少 $localOps" }
& scp -i $KeyPath -o IdentitiesOnly=yes $localOps "${SshHost}:/root/deploy-tmp/deploy.sh"
if ($LASTEXITCODE -ne 0) { throw '上传 deploy.sh 失败' }
$flags = @()
if ($SkipSrc) { $flags += '--no-src' }
if ($SkipWeb) { $flags += '--no-web' }
# ★D8：把本地的提交号带给服务器，落成 /opt/aragon-trading/VERSION ——
# `/api/v1/health` 会读它，于是"线上是哪个提交"不再只能靠 sha256 反推。
$commit = 'unknown'
try { $commit = (& git rev-parse --short HEAD 2>$null).Trim() } catch { $commit = 'unknown' }
if (-not $commit) { $commit = 'unknown' }
$flags += "--commit=$commit"
$flagStr = ($flags -join ' ')
& ssh @sshOpts $SshHost "bash /root/deploy-tmp/deploy.sh $flagStr"
if ($LASTEXITCODE -ne 0) { throw '远程部署失败（看上面输出）' }

if ($Wait -gt 0) { Start-Sleep -Seconds $Wait }

# ── 5. 本机视角验收 ─────────────────────────────────────────────────────────
Step "本机验收 https://$Domain"
try {
    $r = Invoke-WebRequest -Uri "https://$Domain/" -UseBasicParsing -TimeoutSec 20
    Ok "首页 $($r.StatusCode) ($([math]::Round($r.RawContentLength/1KB,1)) KB)"
    $h = Invoke-RestMethod -Uri "https://$Domain/api/v1/health" -TimeoutSec 20
    Ok "health status=$($h.status) db=$($h.db) commit=$($h.commit)"
    # ★ 验收条款「health 的 commit 为本次新 HEAD 的短 SHA」在这里机器化：
    #   只看 status/db 会让「VERSION 没写进去 / 写进了上一轮提交号」这类发版事故
    #   以绿色通过。health 读的是 /opt/aragon-trading/VERSION，而它由本次
    #   `--commit=$commit` 写入 —— 两者不等就说明线上跑的不是本次提交。
    if ($h.status -ne 'ok' -or $h.db -ne 'ok') {
        throw "health 不健康: status=$($h.status) db=$($h.db)"
    }
    if ("$($h.commit)" -ne "$commit") {
        throw "health commit=$($h.commit) 与本次 HEAD $commit 不一致（VERSION 未落盘或线上跑的是旧版）"
    }
    Ok "commit 校验通过: $($h.commit)"
    $c = Invoke-RestMethod -Uri "https://$Domain/api/v1/capabilities" -TimeoutSec 30
    Ok "agentMode=$($c.agentMode) canStructured=$($c.aragon.canStructured) degraded=$($c.aragon.degradedReason)"
    if ($r.Content -notmatch 'Aragon Research Terminal') { Warn '页面标题没匹配到，检查 web 产物' }
} catch {
    throw "验收失败: $($_.Exception.Message)"
}

Step '完成'
Write-Host "    https://$Domain" -ForegroundColor Green
Write-Host "    运维手册: /opt/aragon-trading/ops/README.md" -ForegroundColor Gray
Write-Host "    只读冒烟: bash /opt/aragon-trading/deploy/ops/smoke.sh  （install.sh 也会装到 ops/smoke.sh）" -ForegroundColor Gray
