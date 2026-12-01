# fastapi-scaffold installer for Windows (no administrator rights needed)
#
#   Install:        powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/svendou/fastapi-scaffold-cli/main/install.ps1 | iex"
#   Via mirror:     powershell -ExecutionPolicy ByPass -c "[Environment]::SetEnvironmentVariable('FASTAPI_SCAFFOLD_MIRROR','1'); irm https://gh-proxy.com/https://raw.githubusercontent.com/svendou/fastapi-scaffold-cli/main/install.ps1 | iex"
#
# This file is intentionally ASCII-only: Windows PowerShell 5.1 reads BOM-less script files with the
# ANSI code page, which breaks non-ASCII text. Chinese documentation lives in README.md.
#
# What it does: download the exe from the GitHub Release -> verify SHA-256 -> copy it to
# %LOCALAPPDATA%\Microsoft\WindowsApps, which is already on the user PATH on Windows 10/11,
# so no environment variable changes are needed.
#
# Environment variables (set them before running the command above):
#   FASTAPI_SCAFFOLD_VERSION      pin a version, e.g. 0.2.0 (default: latest)
#   FASTAPI_SCAFFOLD_INSTALL_DIR  install directory
#   FASTAPI_SCAFFOLD_MIRROR       1 = use the default mirror (gh-proxy.com), or a custom mirror URL.
#                                 Falls back to GitHub directly if the mirror fails.
#   FASTAPI_SCAFFOLD_BASE_URL     your own download URL (must contain the same files and SHA256SUMS.txt)
#   FASTAPI_SCAFFOLD_SKIP_VERIFY  1 = skip SHA-256 verification (not recommended)

function Get-FromSources {
    # Try each source in order; return the source that worked.
    param(
        [string]$Name,
        [string]$Dest,
        [string[]]$Sources,
        [int]$TimeoutSec = 600
    )
    foreach ($source in $Sources) {
        try {
            Invoke-WebRequest -UseBasicParsing -Uri "$source/$Name" -OutFile $Dest -TimeoutSec $TimeoutSec
            return $source
        } catch {
            Write-Host "  source unavailable, trying the next one: $source"
        }
    }
    throw "Download failed from every source: $Name"
}

function Install-FastapiScaffold {
    $ErrorActionPreference = 'Stop'
    # Windows PowerShell 5.1 renders a progress bar that slows downloads down dramatically
    $ProgressPreference = 'SilentlyContinue'
    [Net.ServicePointManager]::SecurityProtocol =
        [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

    $repo = 'svendou/fastapi-scaffold-cli'
    $defaultMirror = 'https://gh-proxy.com'
    $asset = 'fastapi-scaffold-cli-windows-x64.exe'
    if (-not [Environment]::Is64BitOperatingSystem) {
        throw 'Only 64-bit Windows is supported.'
    }

    if ($env:FASTAPI_SCAFFOLD_VERSION) {
        $version = $env:FASTAPI_SCAFFOLD_VERSION.TrimStart('v')
        $direct = "https://github.com/$repo/releases/download/cli-v$version"
    } else {
        $direct = "https://github.com/$repo/releases/latest/download"
    }

    # The program file is tried in $bases order; the (tiny) checksum file in $sumsBases order.
    if ($env:FASTAPI_SCAFFOLD_BASE_URL) {
        $direct = $env:FASTAPI_SCAFFOLD_BASE_URL.TrimEnd('/')
        $bases = @($direct)
        $sumsBases = @($direct)
    } elseif ($env:FASTAPI_SCAFFOLD_MIRROR) {
        $mirror = $env:FASTAPI_SCAFFOLD_MIRROR
        if (@('1', 'true', 'yes') -contains $mirror) { $mirror = $defaultMirror }
        $mirror = $mirror.TrimEnd('/')
        Write-Host "Using mirror: $mirror (falls back to GitHub directly if it fails)"
        $bases = @("$mirror/$direct", $direct)
        # Prefer fetching the checksum file straight from GitHub: even if the program file came through
        # a third-party mirror, a tampered file will then fail verification.
        $sumsBases = @($direct, "$mirror/$direct")
    } else {
        $bases = @($direct)
        $sumsBases = @($direct)
    }

    $dir = $env:FASTAPI_SCAFFOLD_INSTALL_DIR
    if (-not $dir) { $dir = Join-Path $env:LOCALAPPDATA 'Microsoft\WindowsApps' }
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    $dest = Join-Path $dir 'fastapi-scaffold.exe'

    $tmp = Join-Path ([IO.Path]::GetTempPath()) ('fastapi-scaffold-' + [Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $tmp | Out-Null
    try {
        $file = Join-Path $tmp $asset
        Write-Host "Downloading $asset ..."
        try {
            [void](Get-FromSources -Name $asset -Dest $file -Sources $bases -TimeoutSec 300)
        } catch {
            if (-not $env:FASTAPI_SCAFFOLD_MIRROR -and -not $env:FASTAPI_SCAFFOLD_BASE_URL) {
                throw ("Cannot download from GitHub. If your network blocks it, use the mirror installer:`n" +
                    "  powershell -ExecutionPolicy ByPass -c `"[Environment]::SetEnvironmentVariable('FASTAPI_SCAFFOLD_MIRROR','1'); " +
                    "irm $defaultMirror/https://raw.githubusercontent.com/$repo/main/install.ps1 | iex`"")
            }
            throw
        }

        if ($env:FASTAPI_SCAFFOLD_SKIP_VERIFY -ne '1') {
            $sums = Join-Path $tmp 'SHA256SUMS.txt'
            $sumsSource = Get-FromSources -Name 'SHA256SUMS.txt' -Dest $sums -Sources $sumsBases -TimeoutSec 20
            $line = Get-Content $sums | Where-Object { ($_ -split '\s+')[1] -eq $asset } | Select-Object -First 1
            if (-not $line) { throw "$asset not found in SHA256SUMS.txt" }
            $expected = ($line -split '\s+')[0]
            $actual = (Get-FileHash -Algorithm SHA256 -Path $file).Hash
            if ($expected -ne $actual) { throw 'SHA-256 verification failed; the downloaded file was discarded.' }
            if ($sumsSource -eq $direct) {
                Write-Host 'SHA-256 verified (checksum file from GitHub)'
            } else {
                Write-Host 'SHA-256 verified (note: the checksum file also came from the mirror, so this only detects corruption, not a malicious mirror)'
            }
        }

        try {
            Move-Item -Force -Path $file -Destination $dest
        } catch {
            throw "Cannot write $dest. If fastapi-scaffold is running, close it and try again."
        }
    } finally {
        Remove-Item -Recurse -Force -Path $tmp -ErrorAction SilentlyContinue
    }

    Write-Host ''
    Write-Host "[OK] Installed: $dest"
    & $dest --version

    $onPath = ($env:Path -split ';') | Where-Object { $_.TrimEnd('\') -eq $dir.TrimEnd('\') }
    if (-not $onPath) {
        Write-Host "Note: $dir is not on PATH. Add it to PATH or run the exe by its full path."
    }

    Write-Host ''
    Write-Host 'Next steps:'
    Write-Host '  fastapi-scaffold new .\my-api       # create a project'
    Write-Host 'If this window says the command is not found, open a new terminal.'
}

# Everything is defined before it runs, so an interrupted download never executes a truncated script.
Install-FastapiScaffold
