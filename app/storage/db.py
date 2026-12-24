# app/storage/db.py

import mysql.connector
from mysql.connector import pooling
from app.config import Config


class Database:

    _pool = None

    @classmethod
    def bootstrap_database(cls):
        """Auto-create database if it does not exist on MySQL server"""
        try:
            conn = mysql.connector.connect(
                host=Config.DB_HOST,
                port=Config.DB_PORT,
                user=Config.DB_USER,
                password=Config.DB_PASSWORD
            )
            cursor = conn.cursor()
            cursor.execute(f"CREATE DATABASE IF NOT EXISTS `{Config.DB_NAME}`")
            conn.commit()
            cursor.close()
            conn.close()
            print(f"✅ Verified/created database '{Config.DB_NAME}'")
        except mysql.connector.Error as err:
            print(f"⚠️ Warning during database bootstrap: {err}")

    @classmethod
    def init_pool(cls):
        # Auto-create database first
        cls.bootstrap_database()

        cls._pool = pooling.MySQLConnectionPool(
            pool_name="mypool",
            pool_size=5,
            host=Config.DB_HOST,
            port=Config.DB_PORT,
            user=Config.DB_USER,
            password=Config.DB_PASSWORD,
            database=Config.DB_NAME
        )

    @classmethod
    def get_connection(cls):
        if cls._pool is None:
            cls.init_pool()
        return cls._pool.get_connection()