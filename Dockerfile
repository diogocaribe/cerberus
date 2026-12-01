FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ACCEPT_EULA=Y

# Microsoft ODBC Driver 18 for SQL Server + unixODBC
RUN apt-get update \
 && apt-get install -y --no-install-recommends curl gnupg ca-certificates \
 && curl -fsSL https://packages.microsoft.com/keys/microsoft.asc \
      | gpg --dearmor -o /usr/share/keyrings/microsoft-prod.gpg \
 && echo "deb [arch=amd64,arm64 signed-by=/usr/share/keyrings/microsoft-prod.gpg] https://packages.microsoft.com/debian/12/prod bookworm main" \
      > /etc/apt/sources.list.d/mssql-release.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends msodbcsql18 mssql-tools18 unixodbc-dev \
      tdsodbc freetds-bin \
 && apt-get purge -y gnupg && apt-get autoremove -y \
 && rm -rf /var/lib/apt/lists/*

ENV PATH="$PATH:/opt/mssql-tools18/bin"

# Registra o FreeTDS no unixODBC (para SQL Server antigo: 2000/2005/2008)
RUN grep -q '^\[FreeTDS\]' /etc/odbcinst.ini || printf '[FreeTDS]\nDescription=FreeTDS ODBC\nDriver=%s\n' \
      "$(find /usr/lib -name libtdsodbc.so | head -1)" >> /etc/odbcinst.ini

# Permite TLS 1.0+ e assinaturas legadas (SHA1) para servidores SQL Server antigos
# (2008 e anteriores). Sem isso o ODBC Driver 18 falha com "legacy sigalg disallowed".
RUN printf '%s\n' \
      'openssl_conf = openssl_init' \
      '[openssl_init]' \
      'ssl_conf = ssl_sect' \
      '[ssl_sect]' \
      'system_default = system_default_sect' \
      '[system_default_sect]' \
      'MinProtocol = TLSv1' \
      'CipherString = DEFAULT@SECLEVEL=0' \
      > /etc/ssl/openssl-legacy.cnf
ENV OPENSSL_CONF=/etc/ssl/openssl-legacy.cnf

WORKDIR /app

RUN pip install --no-cache-dir poetry \
 && poetry config virtualenvs.create false

COPY pyproject.toml poetry.lock* README.md ./
RUN poetry install --no-root --no-interaction --no-ansi

COPY . .

CMD ["python", "-m", "cerberus.db.conexao"]
