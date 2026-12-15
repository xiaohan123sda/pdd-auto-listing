@echo off
chcp 65001 >nul
REM ============================================================
REM  拼多多自动上架管理平台 —— 一键启动脚本
REM  使用前请先在下方填好你的 API 密钥，或在环境变量中设置
REM ============================================================

cd /d %~dp0

REM === Python 路径（根据你电脑上的实际安装位置修改） ===
set PYTHON=C:\Users\韩青利\AppData\Local\Programs\Python\Python312\python.exe

REM === 拼多多开放平台密钥（上线前必填！） ===
REM 在 https://open.pinduoduo.com 申请后获取
set PDD_CLIENT_ID=
set PDD_CLIENT_SECRET=
set PDD_ACCESS_TOKEN=

REM === OAuth 回调地址 ===
REM 本地开发保持 http://127.0.0.1:5000/auth/callback
REM 公网部署改成你的域名，如 https://yourdomain.com/auth/callback
set OAUTH_REDIRECT_URI=http://127.0.0.1:5000/auth/callback

REM === Flask 密钥（部署必改！随便一串随机字符） ===
set FLASK_SECRET_KEY=pdd-auto-listing-prod-change-me-2025

REM === 上架规则 ===
set LISTING_DAILY_LIMIT=10
set LISTING_SCHEDULE=09:00,14:00,19:00
set LISTING_MIN_MARKUP=0.20
set LISTING_OFFSHELF_DAYS=7

echo.
echo ========================================
echo  拼多多自动上架管理平台 启动中...
echo ========================================
echo Python: %PYTHON%
echo 目录:   %cd%
echo.

%PYTHON% app.py

pause
