"""首次启动初始化：创建默认本地用户 + 自动 schema 迁移"""
from werkzeug.security import generate_password_hash
from db.database import SessionLocal, engine, Base
from db.models import User, PddShop


def init_db():
    # 自动创建不存在的表
    Base.metadata.create_all(bind=engine)

    db = SessionLocal()
    try:
        # 默认管理员账号（仅首次）
        existing = db.query(User).filter(User.username == "admin").first()
        if not existing:
            admin = User(
                username="admin",
                password_hash=generate_password_hash("admin123"),
                display_name="管理员",
                is_admin=True,
                is_active=True,
            )
            db.add(admin)
            print("✅ 创建默认账号: admin / admin123")

        # 如果没有任何用户，也给一个示例用户
        count = db.query(User).count()
        if count == 0:
            demo = User(
                username="demo",
                password_hash=generate_password_hash("demo123"),
                display_name="测试用户",
                is_active=True,
            )
            db.add(demo)
            print("✅ 创建演示账号: demo / demo123")

        db.commit()
    finally:
        db.close()


if __name__ == "__main__":
    init_db()
