package com.neighborhood.board.support;

import io.zonky.test.db.postgres.embedded.EmbeddedPostgres;

import java.io.IOException;

/**
 * 本机没有 Docker 时，用测试依赖里的 PostgreSQL 16 二进制起一个开发库。
 * 用法见 idea-app/README.md。进程保持前台运行，直到被中断。
 */
public final class LocalPostgres {

    private LocalPostgres() {
    }

    public static void main(String[] args) throws Exception {
        int port = args.length > 0 ? Integer.parseInt(args[0]) : 54329;
        EmbeddedPostgres postgres = EmbeddedPostgres.builder().setPort(port).start();
        Runtime.getRuntime().addShutdownHook(new Thread(() -> {
            try {
                postgres.close();
            } catch (IOException ignored) {
                // 进程退出时关闭数据目录。
            }
        }));
        System.out.println("JDBC_URL=jdbc:postgresql://127.0.0.1:" + postgres.getPort() + "/postgres");
        System.out.println("JDBC_USERNAME=postgres");
        System.out.println("JDBC_PASSWORD=postgres");
        Thread.currentThread().join();
    }
}
