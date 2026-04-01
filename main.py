from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, validator
from typing import Optional, List
import databases
import sqlalchemy
import os

# ─── Database ─────────────────────────────────────────────────────────────────
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://postgres:dedinsaid0@localhost:5432/techstore"
)

database = databases.Database(DATABASE_URL)
metadata = sqlalchemy.MetaData()

# ─── Tables ───────────────────────────────────────────────────────────────────
categories_table = sqlalchemy.Table(
    "categories",
    metadata,
    sqlalchemy.Column("id", sqlalchemy.Integer, primary_key=True, autoincrement=True),
    sqlalchemy.Column("name", sqlalchemy.String(255), nullable=False),
    sqlalchemy.Column("description", sqlalchemy.Text, nullable=True),
)

products_table = sqlalchemy.Table(
    "products",
    metadata,
    sqlalchemy.Column("id", sqlalchemy.Integer, primary_key=True, autoincrement=True),
    sqlalchemy.Column("name", sqlalchemy.String(255), nullable=False),
    sqlalchemy.Column("price", sqlalchemy.Numeric(10, 2), nullable=False),
    sqlalchemy.Column("stock", sqlalchemy.Integer, default=0),
    sqlalchemy.Column("category_id", sqlalchemy.Integer, sqlalchemy.ForeignKey("categories.id"), nullable=False),
)

engine = sqlalchemy.create_engine(DATABASE_URL)
metadata.create_all(engine)

# ─── App ──────────────────────────────────────────────────────────────────────
app = FastAPI(
    title="TechStore API",
    description="REST API для интернет-магазина TechStore",
    version="1.0.0"
)


# ─── Schemas ──────────────────────────────────────────────────────────────────
class CategoryCreate(BaseModel):
    name: str
    description: Optional[str] = None

    @validator("name")
    def name_not_empty(cls, v):
        if not v.strip():
            raise ValueError("Название категории не может быть пустым")
        return v.strip()


class CategoryOut(BaseModel):
    id: int
    name: str
    description: Optional[str]


class ProductCreate(BaseModel):
    name: str
    price: float
    stock: int = 0
    category_id: int

    @validator("name")
    def name_not_empty(cls, v):
        if not v.strip():
            raise ValueError("Название товара не может быть пустым")
        return v.strip()

    @validator("price")
    def price_positive(cls, v):
        if v < 0:
            raise ValueError("Цена не может быть отрицательной")
        return v

    @validator("stock")
    def stock_non_negative(cls, v):
        if v < 0:
            raise ValueError("Количество на складе не может быть отрицательным")
        return v


class ProductUpdate(BaseModel):
    price: Optional[float] = None
    stock: Optional[int] = None

    @validator("price")
    def price_positive(cls, v):
        if v is not None and v < 0:
            raise ValueError("Цена не может быть отрицательной")
        return v

    @validator("stock")
    def stock_non_negative(cls, v):
        if v is not None and v < 0:
            raise ValueError("Количество на складе не может быть отрицательным")
        return v


class ProductOut(BaseModel):
    id: int
    name: str
    price: float
    stock: int
    category_id: int


# ─── Lifecycle ────────────────────────────────────────────────────────────────
@app.on_event("startup")
async def startup():
    await database.connect()


@app.on_event("shutdown")
async def shutdown():
    await database.disconnect()


# ─── CATEGORIES ───────────────────────────────────────────────────────────────

@app.post("/categories", response_model=CategoryOut, status_code=201, tags=["Categories"])
async def create_category(category: CategoryCreate):
    """Создание новой категории"""
    query = categories_table.insert().values(
        name=category.name,
        description=category.description
    )
    cat_id = await database.execute(query)
    return {"id": cat_id, "name": category.name, "description": category.description}


@app.get("/categories", response_model=List[CategoryOut], tags=["Categories"])
async def get_categories():
    """Получение всех категорий"""
    rows = await database.fetch_all(categories_table.select())
    return [dict(r) for r in rows]


# ─── PRODUCTS ─────────────────────────────────────────────────────────────────

@app.get("/products", response_model=List[ProductOut], tags=["Products"])
async def get_products(category: Optional[int] = Query(None, description="ID категории для фильтрации")):
    """Список всех товаров. Опционально — фильтрация по category=ID"""
    query = products_table.select()
    if category is not None:
        query = query.where(products_table.c.category_id == category)
    rows = await database.fetch_all(query)
    return [dict(r) for r in rows]


@app.post("/products", response_model=ProductOut, status_code=201, tags=["Products"])
async def create_product(product: ProductCreate):
    """Добавление нового товара с проверкой существования категории"""
    # Проверяем что категория существует
    cat = await database.fetch_one(
        categories_table.select().where(categories_table.c.id == product.category_id)
    )
    if not cat:
        raise HTTPException(
            status_code=404,
            detail=f"Категория с id={product.category_id} не найдена"
        )

    query = products_table.insert().values(
        name=product.name,
        price=product.price,
        stock=product.stock,
        category_id=product.category_id
    )
    prod_id = await database.execute(query)
    return {
        "id": prod_id,
        "name": product.name,
        "price": product.price,
        "stock": product.stock,
        "category_id": product.category_id
    }


@app.patch("/products/{id}", response_model=ProductOut, tags=["Products"])
async def update_product(id: int, data: ProductUpdate):
    """Обновление цены или количества товара"""
    existing = await database.fetch_one(
        products_table.select().where(products_table.c.id == id)
    )
    if not existing:
        raise HTTPException(
            status_code=404,
            detail=f"Товар с id={id} не найден"
        )

    updates = {k: v for k, v in data.dict().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="Нет данных для обновления")

    await database.execute(
        products_table.update().where(products_table.c.id == id).values(**updates)
    )

    updated = await database.fetch_one(
        products_table.select().where(products_table.c.id == id)
    )
    return dict(updated)


@app.delete("/products/{id}", tags=["Products"])
async def delete_product(id: int):
    """Удаление товара"""
    existing = await database.fetch_one(
        products_table.select().where(products_table.c.id == id)
    )
    if not existing:
        raise HTTPException(
            status_code=404,
            detail=f"Товар с id={id} не найден"
        )

    await database.execute(
        products_table.delete().where(products_table.c.id == id)
    )
    return {"message": f"Товар с id={id} успешно удалён"}