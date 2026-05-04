FROM python:3.11-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PHOTOS_DIR=/data/photos \
    INVENTORY_DB_PATH=/data/inventory.db

COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY home_inventory_app/requirements.txt home_inventory_app/requirements.txt
RUN pip install -r home_inventory_app/requirements.txt

COPY . .
RUN pip install -e .

EXPOSE 8000
CMD ["python", "-m", "home_inventory_app.run"]
