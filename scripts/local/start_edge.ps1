# （本文件以带 BOM 的 UTF-8 保存，Windows PowerShell 5.1 才能正确读取中文）
# 端云协同模式启动（机构本地电脑）：本机显卡运行自训练理解小模型（llama.cpp），云端千问负责润色、回复和资料解析。
# 说明与实测见 docs/edge-cloud.md。
#
# 准备（一次）：在 $ModelDir 下放好
#   eduvision-understand-exp04-Q8_0.gguf   从 https://www.modelscope.cn/models/Harri0930/HZ-EduPulse-Understand-1.7B 的 gguf/ 下载
#   llama-cuda\                            llama.cpp Windows CUDA 版（llama-bNNNN-bin-win-cuda-13.4-x64.zip + cudart-llama-bin-win-cuda-13.4-x64.zip 解压到同一目录）
# 用法（PowerShell，在 newhackersong 目录下）：
#   powershell -ExecutionPolicy Bypass -File scripts\local\start_edge.ps1              # 启动本地小模型 + 后端（前台运行，Ctrl+C 结束）
#   powershell -ExecutionPolicy Bypass -File scripts\local\start_edge.ps1 -ModelOnly   # 只启动本地小模型并检查，然后关闭
param(
    [string]$ModelDir = $(if ($env:EDU_MODEL_DIR) { $env:EDU_MODEL_DIR } else { Join-Path $HOME 'harri\models' }),
    [int]$Port = 8090,
    [switch]$ModelOnly
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$server = Join-Path $ModelDir 'llama-cuda\llama-server.exe'
$model = Join-Path $ModelDir 'eduvision-understand-exp04-Q8_0.gguf'
foreach ($f in $server, $model) { if (-not (Test-Path $f)) { throw "没有找到 $f（准备步骤见脚本开头）" } }

# 本次运行的临时访问密钥：只在内存里，不写进文件；小模型服务只监听本机地址
$key = [Convert]::ToBase64String((1..18 | ForEach-Object { Get-Random -Maximum 256 })).TrimEnd('=').Replace('+', 'A').Replace('/', 'B')
$log = Join-Path $ModelDir 'llama-server.log'
$serverArgs = @('-m', $model, '--host', '127.0.0.1', '--port', $Port, '-ngl', '99', '-c', '2048', '-np', '1', '--jinja',
          '--alias', 'eduvision-understand', '--api-key', $key)
$proc = Start-Process -FilePath $server -ArgumentList $serverArgs -WindowStyle Hidden -PassThru -RedirectStandardError $log
try {
    $ready = $false
    for ($i = 0; $i -lt 60 -and -not $ready; $i++) {
        Start-Sleep -Milliseconds 500
        if ($proc.HasExited) { throw "小模型服务启动失败，查看日志：$log" }
        try {
            Invoke-WebRequest -Uri "http://127.0.0.1:$Port/v1/models" -Headers @{ Authorization = "Bearer $key" } -UseBasicParsing -TimeoutSec 2 | Out-Null
            $ready = $true
        } catch {}
    }
    if (-not $ready) { throw "小模型服务 30 秒内没有就绪，查看日志：$log" }
    Write-Host "本地小模型已就绪：http://127.0.0.1:$Port/v1（RTX 显卡，Q8_0）"
    if ($ModelOnly) { return }

    foreach ($n in 'DASHSCOPE_API_KEY', 'ADMIN_KEY') { Set-Item -Path "env:$n" -Value ([Environment]::GetEnvironmentVariable($n, 'User')) }
    $env:SMALL_MODEL_URL = "http://127.0.0.1:$Port/v1"
    $env:SMALL_MODEL_KEY = $key
    $env:SMALL_MODEL_TIMEOUT = '2'          # 本机实测单句 p90 0.96 秒、最长 1.37 秒
    Set-Location (Join-Path $root 'backend')
    Write-Host "启动后端：http://127.0.0.1:8000 （理解：本地小模型；润色 / 回复 / 资料解析：千问）"
    & .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
} finally {
    if (-not $proc.HasExited) { Stop-Process -Id $proc.Id -Force; $proc.WaitForExit(5000) | Out-Null }
    Write-Host '本地小模型服务已关闭'
}
