import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.Executors;
import java.util.concurrent.Semaphore;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.LongAdder;

/** A local quote endpoint with a finite number of downstream pricing slots. */
public final class QuoteService {
    private static final int[] LIMITS_MS = {5, 10, 25, 50, 100, 250, 500, 1000};
    private final LongAdder[] buckets = new LongAdder[LIMITS_MS.length];
    private final LongAdder ok = new LongAdder();
    private final LongAdder rejected = new LongAdder();
    private final LongAdder totalNanos = new LongAdder();
    private final Semaphore slots;
    private final int capacity;
    private final int latencyMs;
    private final int timeoutMs;

    QuoteService(int capacity, int latencyMs, int timeoutMs) {
        if (capacity < 1 || latencyMs < 1 || timeoutMs < 0) throw new IllegalArgumentException();
        this.capacity = capacity;
        this.slots = new Semaphore(capacity, true);
        this.latencyMs = latencyMs;
        this.timeoutMs = timeoutMs;
        for (int i = 0; i < buckets.length; i++) buckets[i] = new LongAdder();
    }

    private static void respond(HttpExchange exchange, int status, String type, String body) throws IOException {
        try (exchange) {
            byte[] data = body.getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().set("Content-Type", type);
            exchange.sendResponseHeaders(status, data.length);
            exchange.getResponseBody().write(data);
        }
    }

    private void quote(HttpExchange exchange) throws IOException {
        long start = System.nanoTime();
        boolean admitted = false;
        try {
            if (slots.tryAcquire(timeoutMs, TimeUnit.MILLISECONDS)) {
                try {
                    Thread.sleep(latencyMs);
                    admitted = true;
                } finally {
                    slots.release();
                }
            }
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
        }
        long elapsed = System.nanoTime() - start;
        totalNanos.add(elapsed);
        for (int i = 0; i < buckets.length; i++) {
            if (elapsed <= LIMITS_MS[i] * 1_000_000L) buckets[i].increment();
        }
        if (admitted) {
            ok.increment();
            respond(exchange, 200, "application/json", "{\"pair\":\"EURUSD\",\"bid\":1.1091,\"ask\":1.1093}\n");
        } else {
            rejected.increment();
            respond(exchange, 503, "text/plain", "pricing capacity unavailable\n");
        }
    }

    private String metrics() {
        long success = ok.sum();
        long busy = rejected.sum();
        long total = success + busy;
        StringBuilder out = new StringBuilder("# TYPE quote_requests_total counter\n");
        out.append("quote_requests_total{code=\"200\"} ").append(success).append('\n');
        out.append("quote_requests_total{code=\"503\"} ").append(busy).append('\n');
        out.append("# TYPE quote_inflight gauge\nquote_inflight ").append(capacity - slots.availablePermits()).append('\n');
        out.append("# TYPE quote_duration_seconds histogram\n");
        for (int i = 0; i < buckets.length; i++) {
            out.append("quote_duration_seconds_bucket{le=\"").append(LIMITS_MS[i] / 1000.0)
               .append("\"} ").append(buckets[i].sum()).append('\n');
        }
        out.append("quote_duration_seconds_bucket{le=\"+Inf\"} ").append(total).append('\n');
        out.append("quote_duration_seconds_sum ").append(totalNanos.sum() / 1e9).append('\n');
        out.append("quote_duration_seconds_count ").append(total).append('\n');
        return out.toString();
    }

    public static void main(String[] args) throws IOException {
        var app = new QuoteService(Integer.parseInt(args[0]), Integer.parseInt(args[1]), Integer.parseInt(args[2]));
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 128);
        server.createContext("/quote", app::quote);
        server.createContext("/metrics", ex -> respond(ex, 200, "text/plain; version=0.0.4", app.metrics()));
        server.setExecutor(Executors.newVirtualThreadPerTaskExecutor());
        server.start();
        System.out.println(server.getAddress().getPort());
    }
}
