# -*- coding: utf-8 -*-
"""
Информационная система "Учет техники техникума"
Версия 2.1 - расширенная функциональность, корректный экспорт CSV (UTF-8 + BOM)
ПМ.06 Сопровождение информационных систем
"""

from flask import Flask, render_template, request, redirect, url_for, flash, Response
import sqlite3
import csv
import io
from datetime import datetime

app = Flask(__name__)
app.secret_key = 'uchet_tehniki_secret_key_2026_v21'

DATABASE = 'database.db'


# ==================== РАБОТА С БАЗОЙ ДАННЫХ ====================

def get_db_connection():
    """Создание подключения к базе данных"""
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Создание таблиц и миграция старой базы при необходимости"""
    conn = get_db_connection()

    conn.execute('''
        CREATE TABLE IF NOT EXISTS equipment (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            inv_number TEXT NOT NULL UNIQUE,
            cabinet TEXT NOT NULL,
            responsible TEXT NOT NULL,
            status TEXT NOT NULL,
            purchase_date TEXT,
            warranty_until TEXT,
            notes TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')

    conn.execute('''
        CREATE TABLE IF NOT EXISTS history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            equipment_id INTEGER,
            action TEXT NOT NULL,
            old_value TEXT,
            new_value TEXT,
            changed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (equipment_id) REFERENCES equipment(id)
        )
    ''')

    # Миграция: если база осталась от версии 1.0 — добавляем недостающие поля
    existing = [row['name'] for row in conn.execute('PRAGMA table_info(equipment)').fetchall()]
    extra_columns = [
        ('purchase_date', 'TEXT'),
        ('warranty_until', 'TEXT'),
        ('notes', 'TEXT'),
        ('created_at', 'TIMESTAMP'),
        ('updated_at', 'TIMESTAMP'),
    ]
    for column, col_type in extra_columns:
        if column not in existing:
            conn.execute(f'ALTER TABLE equipment ADD COLUMN {column} {col_type}')

    conn.commit()
    conn.close()


def log_change(equipment_id, action, old_value=None, new_value=None):
    """Запись события в журнал истории изменений"""
    conn = get_db_connection()
    conn.execute(
        'INSERT INTO history (equipment_id, action, old_value, new_value) VALUES (?, ?, ?, ?)',
        (equipment_id, action, old_value, new_value)
    )
    conn.commit()
    conn.close()


# ==================== МАРШРУТЫ (СТРАНИЦЫ САЙТА) ====================

@app.route('/')
def index():
    """Главная страница: показатели, форма добавления, реестр, поиск и фильтр"""
    conn = get_db_connection()
    search = request.args.get('search', '').strip()
    status_filter = request.args.get('status', '').strip()

    query = 'SELECT * FROM equipment WHERE 1=1'
    params = []

    if search:
        query += ' AND (name LIKE ? OR inv_number LIKE ? OR cabinet LIKE ?)'
        params.extend([f'%{search}%'] * 3)

    if status_filter:
        query += ' AND status = ?'
        params.append(status_filter)

    query += ' ORDER BY id DESC'
    equipment = conn.execute(query, params).fetchall()

    stats = {
        'total': conn.execute('SELECT COUNT(*) FROM equipment').fetchone()[0],
        'ok': conn.execute("SELECT COUNT(*) FROM equipment WHERE status='Исправна'").fetchone()[0],
        'repair': conn.execute("SELECT COUNT(*) FROM equipment WHERE status='Требует ремонта'").fetchone()[0],
        'writeoff': conn.execute("SELECT COUNT(*) FROM equipment WHERE status='Списана'").fetchone()[0],
    }

    conn.close()
    return render_template('index.html', equipment=equipment, search=search,
                           status_filter=status_filter, stats=stats)


@app.route('/add', methods=['POST'])
def add():
    """Добавление новой карточки оборудования"""
    name = request.form.get('name', '').strip()
    inv_number = request.form.get('inv_number', '').strip()
    cabinet = request.form.get('cabinet', '').strip()
    responsible = request.form.get('responsible', '').strip()
    status = request.form.get('status', 'Исправна')
    purchase_date = request.form.get('purchase_date', '').strip()
    warranty_until = request.form.get('warranty_until', '').strip()
    notes = request.form.get('notes', '').strip()

    if not all([name, inv_number, cabinet, responsible]):
        flash('Ошибка: необходимо заполнить обязательные поля!', 'error')
        return redirect(url_for('index'))

    conn = get_db_connection()
    try:
        cursor = conn.execute(
            '''INSERT INTO equipment
               (name, inv_number, cabinet, responsible, status, purchase_date, warranty_until, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
            (name, inv_number, cabinet, responsible, status, purchase_date, warranty_until, notes)
        )
        conn.commit()
        log_change(cursor.lastrowid, 'Добавлена запись', None, f'{name} (инв. №{inv_number})')
        flash('Техника успешно добавлена в базу!', 'success')
    except sqlite3.IntegrityError:
        flash(f'Ошибка: техника с инвентарным номером {inv_number} уже существует!', 'error')
    finally:
        conn.close()

    return redirect(url_for('index'))


@app.route('/edit/<int:id>', methods=['POST'])
def edit(id):
    """Редактирование карточки оборудования"""
    name = request.form.get('name', '').strip()
    inv_number = request.form.get('inv_number', '').strip()
    cabinet = request.form.get('cabinet', '').strip()
    responsible = request.form.get('responsible', '').strip()
    status = request.form.get('status', 'Исправна')
    purchase_date = request.form.get('purchase_date', '').strip()
    warranty_until = request.form.get('warranty_until', '').strip()
    notes = request.form.get('notes', '').strip()

    if not all([name, inv_number, cabinet, responsible]):
        flash('Ошибка: необходимо заполнить обязательные поля!', 'error')
        return redirect(url_for('index'))

    conn = get_db_connection()
    try:
        old_item = conn.execute('SELECT * FROM equipment WHERE id = ?', (id,)).fetchone()

        if old_item and old_item['status'] != status:
            log_change(id, 'Изменён статус', old_item['status'], status)

        if old_item and old_item['responsible'] != responsible:
            log_change(id, 'Изменён ответственный', old_item['responsible'], responsible)

        if old_item and old_item['cabinet'] != cabinet:
            log_change(id, 'Изменён кабинет', old_item['cabinet'], cabinet)

        conn.execute(
            '''UPDATE equipment
               SET name=?, inv_number=?, cabinet=?, responsible=?, status=?,
                   purchase_date=?, warranty_until=?, notes=?, updated_at=CURRENT_TIMESTAMP
               WHERE id=?''',
            (name, inv_number, cabinet, responsible, status,
             purchase_date, warranty_until, notes, id)
        )
        conn.commit()
        flash('Данные о технике успешно обновлены!', 'success')
    except sqlite3.IntegrityError:
        flash('Ошибка: такой инвентарный номер уже используется!', 'error')
    finally:
        conn.close()

    return redirect(url_for('index'))


@app.route('/delete/<int:id>')
def delete(id):
    """Удаление карточки оборудования"""
    conn = get_db_connection()
    item = conn.execute('SELECT * FROM equipment WHERE id = ?', (id,)).fetchone()
    if item:
        log_change(id, 'Удалена запись', f'{item["name"]} (инв. №{item["inv_number"]})', None)
        conn.execute('DELETE FROM equipment WHERE id = ?', (id,))
        conn.commit()
        flash('Запись удалена из базы данных.', 'success')
    conn.close()
    return redirect(url_for('index'))


@app.route('/export')
def export():
    """Выгрузка реестра в CSV (UTF-8 с BOM — Excel открывает без искажений)"""
    conn = get_db_connection()
    equipment = conn.execute('SELECT * FROM equipment ORDER BY id').fetchall()
    conn.close()

    output = io.StringIO()
    writer = csv.writer(output, delimiter=';')
    writer.writerow(['ID', 'Наименование', 'Инв. номер', 'Кабинет', 'Ответственный',
                     'Статус', 'Дата покупки', 'Гарантия до', 'Примечания'])

    for item in equipment:
        writer.writerow([
            item['id'], item['name'], item['inv_number'], item['cabinet'],
            item['responsible'], item['status'], item['purchase_date'] or '',
            item['warranty_until'] or '', item['notes'] or ''
        ])

    # BOM (\ufeff) сообщает Excel, что файл в кодировке UTF-8
    csv_data = '\ufeff' + output.getvalue()
    filename = f'equipment_export_{datetime.now().strftime("%Y%m%d_%H%M%S")}.csv'

    return Response(
        csv_data,
        content_type='text/csv; charset=utf-8',
        headers={'Content-Disposition': f'attachment; filename={filename}'}
    )


@app.route('/history')
def history():
    """Журнал истории изменений (последние 100 событий)"""
    conn = get_db_connection()
    records = conn.execute('''
        SELECT h.*, e.name, e.inv_number
        FROM history h
        LEFT JOIN equipment e ON h.equipment_id = e.id
        ORDER BY h.changed_at DESC, h.id DESC
        LIMIT 100
    ''').fetchall()
    conn.close()
    return render_template('history.html', history=records)


@app.route('/statistics')
def statistics():
    """Статистика по статусам, кабинетам и ответственным лицам"""
    conn = get_db_connection()

    by_status = conn.execute('''
        SELECT status, COUNT(*) as count
        FROM equipment GROUP BY status ORDER BY count DESC
    ''').fetchall()

    by_cabinet = conn.execute('''
        SELECT cabinet, COUNT(*) as count
        FROM equipment GROUP BY cabinet ORDER BY count DESC
    ''').fetchall()

    by_responsible = conn.execute('''
        SELECT responsible, COUNT(*) as count
        FROM equipment GROUP BY responsible ORDER BY count DESC
    ''').fetchall()

    conn.close()
    return render_template('statistics.html', by_status=by_status,
                           by_cabinet=by_cabinet, by_responsible=by_responsible)


# ==================== ЗАПУСК ПРИЛОЖЕНИЯ ====================

if __name__ == '__main__':
    init_db()
    print("=" * 60)
    print("  ИС 'Учет техники техникума' v2.1 запущена!")
    print("  Откройте в браузере: http://127.0.0.1:5000")
    print("=" * 60)
    app.run(debug=True)