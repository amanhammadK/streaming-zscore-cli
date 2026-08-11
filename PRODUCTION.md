# anomaly-detection-dataset

2,000 time series data points with injected anomalies for detection testing

## Quick Start

```bash
npm install && python scripts/generate.py
cp .env.example .env
# Edit .env with your credentials
npm run dev
```


## Tools

- **query** — Query time series by date range or anomaly flag
- **stats** — Get anomaly statistics and distribution

## Docker

```bash
docker build -t anomaly-detection-dataset .
docker run -p 8080:8080 --env-file .env anomaly-detection-dataset
```

## Health Check

```bash
curl http://localhost:8080/health
```

## API

Connect via MCP protocol:
- **SSE endpoint:** `http://localhost:8080/sse`
- **Message endpoint:** `http://localhost:8080/message`

## License

MIT
