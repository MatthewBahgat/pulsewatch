FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /proxy
COPY proxy.py .
RUN useradd --uid 10002 --no-create-home proxyapp
USER proxyapp
EXPOSE 4750
CMD ["python", "proxy.py"]
