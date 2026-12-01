@echo off
REM 一键启动奇想盒最小后端（仅 handle.* 绑定 RPC + 实例推送，无需管理员/重依赖）
REM 关闭此窗口即停止后端服务。
cd /d I:\Projects\Whimbox
"C:\Users\Administrator\.workbuddy\binaries\python\envs\default\Scripts\python.exe" run_rpc_min.py
