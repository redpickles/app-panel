@echo off
setlocal
cd /d "%~dp0"

rem --- Emergency stop: kill App Panel even when the dock is off-screen ---
rem 1) Stops the dock processes: the python processes running THIS folder's
rem    main.py (venv wrapper + worker pair). Other Python apps are never
rem    touched.
rem 2) Resets the dock position in config.json to the failsafe default
rem    (reset_position.py — only settings.dock_side / dock_device change,
rem    atomic write), so the next launch docks somewhere reachable.
powershell -NoProfile -ExecutionPolicy Bypass -Command "$root='%~dp0'; $all=Get-CimInstance Win32_Process; $byId=@{}; foreach($p in $all){$byId[[int]$p.ProcessId]=$p}; $hit=@(); foreach($p in $all){ if($p.Name -ne 'python.exe' -and $p.Name -ne 'pythonw.exe'){continue}; $cl=[string]$p.CommandLine; if($cl -notlike '*main.py*'){continue}; $exe=[string]$p.ExecutablePath; $par=$byId[[int]$p.ParentProcessId]; $pexe=''; if($par){$pexe=[string]$par.ExecutablePath}; if($exe -like ($root+'*') -or $pexe -like ($root+'*') -or $cl -like ('*'+$root+'*')){ $hit+=$p } }; if($hit.Count -eq 0){ Write-Host 'App Panel is not running.'; exit 0 }; foreach($t in $hit){ $cur=Get-CimInstance Win32_Process -Filter ('ProcessId=' + $t.ProcessId); if(-not $cur){ Write-Host ('PID ' + $t.ProcessId + ' already exited'); continue }; if([string]$cur.CommandLine -notlike '*main.py*'){ Write-Host ('PID ' + $t.ProcessId + ' is no longer App Panel - skipped'); continue }; try{ Stop-Process -Id $t.ProcessId -Force -ErrorAction Stop; Write-Host ('Stopped ' + $t.Name + ' (PID ' + $t.ProcessId + ')') }catch{ if(Get-Process -Id $t.ProcessId -ErrorAction SilentlyContinue){ Write-Host ('Could not stop PID ' + $t.ProcessId) }else{ Write-Host ('PID ' + $t.ProcessId + ' already exited') } } }"

if exist "venv\Scripts\python.exe" (
    "venv\Scripts\python.exe" "reset_position.py"
) else (
    echo No venv found - position reset skipped.
)

rem Give a moment to read the result, then close the window.
ping -n 3 127.0.0.1 >nul
endlocal