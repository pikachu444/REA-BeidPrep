param(
    [switch]$InstallOnly,
    [switch]$DryRun,
    [switch]$CreateShortcut,
    [switch]$ForceReinstall,
    [switch]$SetupGeometry,
    [switch]$InstallGeometry,
    [switch]$Console
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$venv = Join-Path $root '.venv-beidprep-replica'
$python = Join-Path $venv 'Scripts\python.exe'
$pythonw = Join-Path $venv 'Scripts\pythonw.exe'
$stamp = Join-Path $venv '.beidprep_replica_env.sha256'
$owner = Join-Path $venv '.beidprep-replica-owner.json'
$batch = Join-Path $root 'BeidPrep_Replica_Install_And_Run.bat'

if ($DryRun) {
    Write-Host "Dry run: BeidPrep Replica environment at $venv"
    if ($ForceReinstall) {
        Write-Host 'Would reinstall .[gui,cad,reconstruction,native-build,nastran].'
    } else {
        Write-Host 'Would reuse a healthy, current environment or install .[gui,cad,reconstruction,native-build,nastran].'
    }
    if ($CreateShortcut) { Write-Host 'Would create BeidPrep Replica.lnk on the Desktop.' }
    if ($InstallGeometry) { Write-Host 'Would install isolated PythonOCC and patched Netgen runtimes.' }
    if ($SetupGeometry) { Write-Host 'Would open CAD and meshing runtime setup.' }
    if (-not $InstallOnly) { Write-Host 'Would start BeidPrep Replica.' }
    return
}

function Find-PathApplication($name) {
    Get-Command $name -CommandType Application -All -ErrorAction SilentlyContinue |
        Where-Object { $_.Source -notlike '*\WindowsApps\*' } |
        Select-Object -First 1 -ExpandProperty Source
}

function Test-Application($executable, $arguments) {
    try {
        & $executable @arguments *> $null
        return $LASTEXITCODE -eq 0
    } catch {
        return $false
    }
}

function Find-Python {
    $probe = 'import sys; assert (3, 11) <= sys.version_info[:2] <= (3, 13)'
    $py = Find-PathApplication 'py.exe'
    if ($py) {
        foreach ($version in '-3.13', '-3.12', '-3.11') {
            if (Test-Application $py @($version, '-I', '-B', '-c', $probe)) { return $py, $version }
        }
    }
    $systemPython = Find-PathApplication 'python.exe'
    if ($systemPython -and (Test-Application $systemPython @('-I', '-B', '-c', $probe))) {
        return $systemPython
    }
}

function Test-Environment {
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { return $false }
    $imports = 'import sys; from pathlib import Path; assert sys.prefix != sys.base_prefix; assert Path(sys.prefix).resolve()==Path(sys.argv[1]).resolve(); from beidprep_replica_bootstrap import assert_isolated_runtime; assert_isolated_runtime(); import PySide6, vtk, gmsh, caelab_prep, numpy, scipy, meshioplusplus, filelock, matplotlib; from caelab_prep.product_identity import PRODUCT_SLUG; assert PRODUCT_SLUG=="beidprep-replica"; assert Path(caelab_prep.__file__).resolve().is_relative_to(Path(sys.argv[2]).resolve()/"src")'
    if (-not $uv) { $imports += '; import pip' }
    Test-Application $python @('-I', '-B', '-c', $imports, $venv, $root)
}

try {
    # Use the current PowerShell installation's cmdlets when launched from another PowerShell version.
    Import-Module (Join-Path $PSHOME 'Modules\Microsoft.PowerShell.Utility')
    $pathBytes = [Text.Encoding]::UTF8.GetBytes($root.ToUpperInvariant())
    $pathHash = (Get-FileHash -InputStream ([IO.MemoryStream]::new($pathBytes))).Hash
    $mutex = [Threading.Mutex]::new($false, "Local\BeidPrepReplica-$pathHash")
    try { $null = $mutex.WaitOne() }
    catch [Threading.AbandonedMutexException] { }

    Push-Location -LiteralPath $root
    try {
        $uv = Find-PathApplication 'uv.exe'
        if (-not $uv -and $env:USERPROFILE) {
            $candidate = Join-Path $env:USERPROFILE '.local\bin\uv.exe'
            if (Test-Path -LiteralPath $candidate -PathType Leaf) { $uv = $candidate }
        }
        if (-not $uv -and $env:LOCALAPPDATA) {
            $candidate = Join-Path $env:LOCALAPPDATA 'hermes\bin\uv.exe'
            if (Test-Path -LiteralPath $candidate -PathType Leaf) { $uv = $candidate }
        }

        $existing = Get-Item -LiteralPath $venv -Force -ErrorAction SilentlyContinue
        if ($existing -and ($existing.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "The environment path must be inside this checkout: $venv"
        }
        # An unmarked directory is not ours, even with -ForceReinstall.
        if ($existing) {
            if (-not (Test-Path -LiteralPath $owner -PathType Leaf)) {
                throw "Existing environment has no BeidPrep Replica ownership record and was preserved: $venv"
            }
            $ownership = Get-Content -LiteralPath $owner -Raw | ConvertFrom-Json
            if ($ownership.product -ne 'beidprep-replica' -or $ownership.root -ne $root) {
                throw "Existing environment belongs to another product or checkout and was preserved: $venv"
            }
            $config = Join-Path $venv 'pyvenv.cfg'
            if (-not (Test-Path -LiteralPath $config -PathType Leaf) -or
                (Get-Content -LiteralPath $config -Raw) -notmatch '(?im)^include-system-site-packages\s*=\s*false\s*$') {
                throw "Existing environment is not isolated and was preserved: $venv"
            }
            if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
                throw "Existing environment cannot be inspected because its Python is missing and was preserved: $venv. Use a new product checkout or restore its own interpreter before retrying."
            }
            $foreign = 'import importlib.metadata as m; import sys,re; from pathlib import Path; assert sys.prefix != sys.base_prefix; assert Path(sys.prefix).resolve()==Path(sys.argv[1]).resolve(); sys.exit(1 if any(m.distributions(name="caelab-prep")) or any(not str(d.metadata.get("Name", "")).strip() or re.sub(r"[-_.]+","-",str(d.metadata.get("Name", "")).lower())=="caelab-prep" for d in m.distributions()) else 0)'
            if (-not (Test-Application $python @('-I','-B','-c',$foreign,$venv))) {
                throw "Existing environment may contain the original CAELab Prep distribution and was preserved: $venv"
            }
        }
        $hash = (Get-FileHash -LiteralPath (Join-Path $root 'pyproject.toml') -Algorithm SHA256).Hash
        $healthy = Test-Environment
        $current = $healthy -and (Test-Path -LiteralPath $stamp -PathType Leaf) -and
            (([string](Get-Content -LiteralPath $stamp -Raw)).Trim() -eq $hash)

        if ($ForceReinstall -or -not $current) {
            if ($uv -and -not (Test-Application $uv @('--version'))) {
                $uv = $null
                $healthy = Test-Environment
            }
            if (-not $healthy) {
                if (-not $uv) {
                    $basePython = @(Find-Python)
                    if (-not $basePython.Count) {
                        throw 'Python 3.11~3.13 또는 uv가 필요합니다. Python 설치: https://www.python.org/downloads/'
                    }
                }
                if ($existing) {
                    if ($existing.FullName -ne $venv) { throw "Unexpected environment path: $($existing.FullName)" }
                    Remove-Item -LiteralPath $existing.FullName -Recurse -Force
                }
                if ($uv) {
                    & $uv venv --seed --python '>=3.11,<3.14' $venv
                } else {
                    $launcherArgs = @($basePython | Select-Object -Skip 1)
                    & $basePython[0] @launcherArgs -I -m venv $venv
                }
                if ($LASTEXITCODE -ne 0) { throw 'BeidPrep Replica 가상환경을 만들 수 없습니다.' }
                @{ product = 'beidprep-replica'; root = $root } | ConvertTo-Json | Set-Content -LiteralPath $owner -Encoding UTF8
            }

            if (Test-Path -LiteralPath $stamp) { Remove-Item -LiteralPath $stamp -Force }
            if ($uv) {
                $options = @(if ($ForceReinstall) { '--reinstall' })
                & $uv pip install --python $python @options -e '.[gui,cad,reconstruction,native-build,nastran]'
            } else {
                $options = @(if ($ForceReinstall) { '--force-reinstall' })
                & $python -I -m pip install @options -e '.[gui,cad,reconstruction,native-build,nastran]'
            }
            if ($LASTEXITCODE -ne 0 -or -not (Test-Environment)) {
                throw 'BeidPrep Replica 의존성을 설치하거나 불러올 수 없습니다.'
            }
            Set-Content -LiteralPath $stamp -Value $hash -Encoding ASCII
        }

        & $python -I (Join-Path $root 'scripts\reconstruction\build_native.py') --if-needed
        if ($LASTEXITCODE -ne 0) { throw 'Native mesh kernel build failed. See the compiler output above.' }
        & $python -I -c 'from caelab_prep.reconstruction.native._loader import load_native; load_native()'
        if ($LASTEXITCODE -ne 0) { throw 'The built native mesh kernel could not be loaded.' }

        if ($InstallGeometry) {
            foreach ($kind in 'cad', 'netgen') {
                & $python -I -m beidprep_replica_bootstrap geometry-setup --install $kind
                if ($LASTEXITCODE -ne 0) { throw "The $kind geometry runtime was not installed. See the reason above." }
            }
        }
        if ($SetupGeometry) {
            & $python -I -m beidprep_replica_bootstrap geometry-setup
            if ($LASTEXITCODE -ne 0) { throw 'Geometry runtime setup failed.' }
        }
        Write-Host 'CAD and Netgen: Tools -> CAD and meshing runtime setup.'

        if ($CreateShortcut) {
            $desktop = [Environment]::GetFolderPath([Environment+SpecialFolder]::DesktopDirectory)
            $shell = New-Object -ComObject WScript.Shell
            $shortcut = $shell.CreateShortcut((Join-Path $desktop 'BeidPrep Replica.lnk'))
            $shortcut.TargetPath = $batch
            $shortcut.WorkingDirectory = $root
            $shortcut.Save()
        }

        if (-not $InstallOnly) {
            $windowStyle = if ($Console) { 'Normal' } else { 'Hidden' }
            $launchPython = if (-not $Console -and (Test-Path -LiteralPath $pythonw -PathType Leaf)) { $pythonw } else { $python }
            Start-Process -FilePath $launchPython -ArgumentList '-I', '-m', 'beidprep_replica_bootstrap', 'gui' -WorkingDirectory $root -WindowStyle $windowStyle
        }
    } finally {
        Pop-Location
        $mutex.ReleaseMutex()
        $mutex.Dispose()
    }
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}
