REM © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
@echo off
rem One-shot host-stopped trim of the scope-recall store (2026-12-08).
rem Runs from Task Scheduler so it survives the gateway kill it performs.
set PYTHONIOENCODING=utf-8
"[本地路径]" ^
  "[本地路径]" 0 ^
  >> "[本地路径]" 2>&1
echo exit=%ERRORLEVEL% >> "[本地路径]"
