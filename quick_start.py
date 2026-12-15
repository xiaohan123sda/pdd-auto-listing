"""quick_start.py —— 最简单启动，无 debug 无 waitress"""
import os
os.environ.pop("DATABASE_URL", None)
os.environ["FLASK_DEBUG"] = "false"

from dotenv import load_dotenv
load_dotenv(".env.local", override=True)

from app import create_app
app = create_app()

print("\n" + "="*60)
print("🚀 拼多多自动上架平台 —— 本地模式")
print("   http://127.0.0.1:5000")
print("   账号: admin / admin123")
print("="*60 + "\n")

app.run(host="127.0.0.1", port=5000, debug=False, use_reloader=False)
