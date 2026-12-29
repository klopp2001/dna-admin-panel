import pytest

# Импортируем ваши НАСТОЯЩИЕ Base и модели из проекта
from app.database import Base  # замените на ваш путь до Base
from sqlalchemy import create_engine
from sqlalchemy.orm import Session


@pytest.fixture
def db_session():
    # Создаём временную БД в памяти
    engine = create_engine("sqlite:///:memory:")

    # SQLAlchemy сама создаст ВСЕ таблицы вашего проекта по реальным моделям
    Base.metadata.create_all(bind=engine)

    with Session(engine) as session:
        yield session

    # После каждого теста таблицы автоматически удаляются
    Base.metadata.drop_all(bind=engine)
