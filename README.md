# Simple FastAPI Backend

Этот проект представляет собой простой FastAPI сервер для обработки контекста страницы через POST запрос и генерации ответа с помощью OpenAI API.

## Установка

1. Установите зависимости:
   ```
   pip install -r requirements.txt
   ```

2. Установите переменную окружения для OpenAI API ключа:
   ```
   export OPENAI_API_KEY=your_api_key_here
   ```
   Или в Windows:
   ```
   set OPENAI_API_KEY=your_api_key_here
   ```

## Запуск

Запустите сервер:
```
uvicorn main:app --host 0.0.0.0 --port 8000
```

Сервер будет доступен по адресу http://localhost:8000

## API

### POST /process

Принимает JSON:
```json
{
  "context": "Контекст страницы"
}
```

Возвращает JSON:
```json
{
  "id": 123,
  "title": "Заголовок новости",
  "content": "Содержание",
  "url": "URL",
  "source": "Источник",
  "trust_rating": 0.85,
  "reasoning": "Обоснование",
  "sources": ["https://source1.com", "https://source2.com"]
}
```

Если API ключ не установлен, возвращается примерный ответ.

## Тестирование

Используйте curl или Postman для отправки POST запроса на http://localhost:8000/process с JSON телом.