from app import create_app

app = create_app()

if __name__ == "__main__":
    # Local development only — production must use Gunicorn:
    #   gunicorn --config gunicorn.conf.py app:app
    app.run(host="127.0.0.1", port=8080, debug=False)

    