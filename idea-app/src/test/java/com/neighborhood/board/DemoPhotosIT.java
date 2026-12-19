package com.neighborhood.board;

import io.zonky.test.db.postgres.embedded.EmbeddedPostgres;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.jdbc.core.JdbcTemplate;
import tools.jackson.databind.json.JsonMapper;

import javax.imageio.ImageIO;
import javax.sql.DataSource;
import java.io.ByteArrayInputStream;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.concurrent.TimeUnit;

import static org.junit.jupiter.api.Assertions.*;

/** Exercise the development script against private, disposable services and storage only. */
class DemoPhotosIT {
    @TempDir Path volume;
    private final JsonMapper json = JsonMapper.builder().build();
    private final HttpClient client = HttpClient.newHttpClient();

    @Test void onlyPristineDemoPostsGetOnePrivateCover() throws Exception {
        try (var pg = EmbeddedPostgres.builder().setPort(0).start()) {
            new JdbcTemplate(pg.getPostgresDatabase()).execute("CREATE DATABASE neighborhood_dev");
            try (var app = new SpringApplicationBuilder(BoardApplication.class).profiles("test").run(
                    "--server.port=0", "--app.photos.root=" + volume, "--app.agent.base-url=", "--app.clock=",
                    "--spring.datasource.url=jdbc:postgresql://127.0.0.1:" + pg.getPort() + "/neighborhood_dev",
                    "--spring.datasource.username=postgres", "--spring.datasource.password=postgres")) {
                String port = app.getEnvironment().getRequiredProperty("local.server.port");
                JdbcTemplate db = new JdbcTemplate(app.getBean(DataSource.class));
                db.execute("""
                        INSERT INTO board.post(community_id,owner_id,category,subtype,title,body,request_key,
                                               created_at,cutoff_at,service_date,slots,state,version)
                        SELECT community_id,id,cat,sub,title,'【演示数据】测试帖',ref,'2026-12-19T10:00:00+08:00',
                               CASE WHEN cat<>'idle' THEN now()+interval '1 day' END,
                               CASE WHEN cat='meal' THEN date '2026-12-19' END,
                               CASE WHEN cat='meal' THEN ARRAY['dinner'] ELSE '{}'::text[] END,vis,ver
                        FROM board.member CROSS JOIN (VALUES
                          ('idle','daily','闲置转让保温杯','listing-demo/v1/2026-12-19/daily','open',1),
                          ('idle','furniture','闲置转让换鞋凳','listing-demo/v1/2026-12-19/furniture','open',1),
                          ('sams','food','山姆芝士面包拼单','listing-demo/v1/2026-12-19/food','open',1),
                          ('meal',null,'韭菜鸡蛋水饺','dev-menu/d001/202612/v1/20261219/dinner/0','open',1),
                          ('meal',null,'白灼虾仁西兰花饭','dev-menu/d001/202612/v1/20261219/dinner/1','open',1),
                          ('meal',null,'韭菜鸡蛋水饺','dev-menu/d001/202612/v1/20261219/dinner/2','hidden',1),
                          ('meal',null,'韭菜鸡蛋水饺','dev-menu/d001/202612/v1/20261219/dinner/3','open',2),
                          ('idle','daily','闲置转让保温杯','resident-authored','open',1)
                        ) AS sample(cat,sub,title,ref,vis,ver)
                        WHERE id IN ('00000000-0000-4000-8000-000000000102','00000000-0000-4000-8000-000000000105')
                        """);
                assertTrue(run(pg, port, false).contains("待补图 5 条"));
                assertEquals(0, db.queryForObject("SELECT count(*) FROM board.post_photo", Integer.class));
                assertTrue(run(pg, port, true).contains("已补首图 5 条"));
                assertTrue(run(pg, port, true).contains("待补图 0 条"));
                assertEquals(5, db.queryForObject("SELECT count(*) FROM board.post_photo", Integer.class));
                var rows = db.queryForList("""
                    SELECT p.id AS post_id, p.title, f.id AS photo_id FROM board.post_photo f
                      JOIN board.post p ON p.id=f.post_id WHERE f.sort_index=0 AND p.state='open'
                      AND p.version=1 AND p.owner_id='00000000-0000-4000-8000-000000000102'
                      AND p.request_key<>'resident-authored'
                    """);
                assertEquals(5, rows.size());
                String base = "http://127.0.0.1:" + port + "/api/v1/";
                String buyer = session(base, "approved"), other = session(base, "other");
                for (var row : rows) {
                    String url = base + "photos/" + row.get("photo_id");
                    var post = json.readTree(get(base + "posts/" + row.get("post_id"), buyer).body());
                    assertEquals(row.get("photo_id").toString(), post.get("photos").get(0).get("photoId").asText());
                    var thumb = ImageIO.read(new ByteArrayInputStream(get(url, buyer).body()));
                    assertEquals(320, Math.max(thumb.getWidth(), thumb.getHeight()));
                    assertEquals(404, get(url, other).statusCode());
                    if (row.get("title").equals("闲置转让保温杯")) {
                        assertArrayEquals(Files.readAllBytes(Path.of("scripts/demo-photos/thermos.jpg")),
                                get(url + "?variant=original", buyer).body());
                    }
                }
            }
        }
    }

    private String run(EmbeddedPostgres pg, String port, boolean apply) throws Exception {
        var builder = new ProcessBuilder("../ai-agent/.venv/bin/python", "-B", "scripts/seed-demo-photos.py", "--port", port);
        if (apply) builder.command().add("--apply");
        builder.environment().put("PGUSER", "postgres");
        builder.environment().put("PGPORT", Integer.toString(pg.getPort()));
        builder.environment().put("PGPASSWORD", "postgres");
        var process = builder.redirectErrorStream(true).start();
        try {
            assertTrue(process.waitFor(45, TimeUnit.SECONDS));
            String output = new String(process.getInputStream().readAllBytes(), java.nio.charset.StandardCharsets.UTF_8);
            assertEquals(0, process.exitValue(), output);
            return output;
        } finally {
            if (process.isAlive()) process.destroyForcibly();
        }
    }

    private String session(String base, String persona) throws Exception {
        var req = HttpRequest.newBuilder(URI.create(base + "dev/sessions")).header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString("{\"persona\":\"" + persona + "\"}")).build();
        return json.readTree(client.send(req, HttpResponse.BodyHandlers.ofByteArray()).body()).get("accessToken").asText();
    }

    private HttpResponse<byte[]> get(String url, String token) throws Exception {
        var req = HttpRequest.newBuilder(URI.create(url)).header("Authorization", "Bearer " + token).GET().build();
        return client.send(req, HttpResponse.BodyHandlers.ofByteArray());
    }
}
