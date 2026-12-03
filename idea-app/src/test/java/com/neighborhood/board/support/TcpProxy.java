package com.neighborhood.board.support;

import java.io.Closeable;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * 把应用的数据库连接引到本机端口，测试可以关掉监听并断开已有套接字，再在同一端口恢复。
 */
public final class TcpProxy implements Closeable {

    private final String upstreamHost;
    private final int upstreamPort;
    private final List<Socket> sockets = new CopyOnWriteArrayList<>();
    private final ExecutorService pool = Executors.newCachedThreadPool(task -> {
        Thread thread = new Thread(task, "pg-proxy");
        thread.setDaemon(true);
        return thread;
    });
    private volatile ServerSocket server;
    private volatile boolean running;
    private int listenPort;

    private TcpProxy(String upstreamHost, int upstreamPort) {
        this.upstreamHost = upstreamHost;
        this.upstreamPort = upstreamPort;
    }

    public static TcpProxy open(String upstreamHost, int upstreamPort) throws IOException {
        TcpProxy proxy = new TcpProxy(upstreamHost, upstreamPort);
        proxy.listen();
        return proxy;
    }

    public int port() {
        return listenPort;
    }

    public synchronized void cut() throws IOException {
        running = false;
        ServerSocket current = server;
        if (current != null) {
            current.close();
        }
        for (Socket socket : sockets) {
            socket.close();
        }
        sockets.clear();
    }

    public synchronized void restore() throws IOException {
        if (running) {
            return;
        }
        listen();
    }

    @Override
    public synchronized void close() throws IOException {
        cut();
        pool.shutdownNow();
    }

    private void listen() throws IOException {
        ServerSocket socket = new ServerSocket();
        socket.setReuseAddress(true);
        socket.bind(new InetSocketAddress("127.0.0.1", listenPort));
        if (listenPort == 0) {
            listenPort = socket.getLocalPort();
        }
        server = socket;
        running = true;
        pool.submit(() -> accept(socket));
    }

    private void accept(ServerSocket mine) {
        while (running && server == mine && !mine.isClosed()) {
            try {
                Socket client = mine.accept();
                sockets.add(client);
                pool.execute(() -> pipe(client));
            } catch (IOException ex) {
                return;
            }
        }
    }

    private void pipe(Socket client) {
        try (Socket upstream = new Socket()) {
            sockets.add(upstream);
            upstream.connect(new InetSocketAddress(upstreamHost, upstreamPort), 1000);
            var copy = pool.submit(() -> {
                try {
                    transfer(client.getInputStream(), upstream.getOutputStream());
                } catch (IOException ignored) {
                    // 切断连接时期望读写失败。
                }
            });
            transfer(upstream.getInputStream(), client.getOutputStream());
            copy.get();
        } catch (Exception ignored) {
            // 切断连接时期望读写失败。
        } finally {
            sockets.remove(client);
            closeQuietly(client);
        }
    }

    private static void transfer(InputStream in, OutputStream out) {
        byte[] buffer = new byte[8192];
        try {
            int read;
            while ((read = in.read(buffer)) >= 0) {
                out.write(buffer, 0, read);
                out.flush();
            }
        } catch (IOException ignored) {
            // 对端关闭。
        }
    }

    private static void closeQuietly(Socket socket) {
        try {
            socket.close();
        } catch (IOException ignored) {
            // 已经关闭。
        }
    }
}
