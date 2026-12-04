package com.neighborhood.board;

import com.neighborhood.board.photo.ResidentPhotos;
import io.zonky.test.db.postgres.embedded.EmbeddedPostgres;
import org.junit.jupiter.api.*;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import javax.imageio.ImageIO;
import javax.sql.DataSource;
import java.awt.image.BufferedImage;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.net.URI;
import java.net.http.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.Base64;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.*;

class ResidentMediaIT {
    private static final JsonMapper JSON = JsonMapper.builder().build();
    private static final HttpClient HTTP = HttpClient.newHttpClient();
    @TempDir static Path volume;
    private static EmbeddedPostgres pg;
    private static ConfigurableApplicationContext app;
    private static JdbcTemplate db;
    private static String base, buyer, seller, other, pending;
    private static final UUID COMMUNITY = id(1);
    private static UUID id(int n) { return UUID.fromString("00000000-0000-4000-8000-%012d".formatted(n)); }

    @BeforeAll static void start() throws Exception {
        pg = EmbeddedPostgres.builder().setPort(0).start();
        app = new SpringApplicationBuilder(BoardApplication.class).profiles("test").run("--server.port=0",
                "--app.photos.root=" + volume, "--app.agent.base-url=",
                "--spring.datasource.url=jdbc:postgresql://127.0.0.1:" + pg.getPort() + "/postgres",
                "--spring.datasource.username=postgres", "--spring.datasource.password=postgres");
        db = new JdbcTemplate(app.getBean(DataSource.class));
        base = "http://127.0.0.1:" + app.getEnvironment().getProperty("local.server.port");
        buyer = session("approved"); seller = session("seller"); other = session("other"); pending = session("pending");
    }

    @AfterAll static void stop() throws Exception {
        if (app != null) app.close();
        if (pg != null) pg.close();
    }

    private static String key() { return UUID.randomUUID().toString(); }
    private static byte[] bytes(String text) { return text.getBytes(StandardCharsets.UTF_8); }
    private static HttpResponse<byte[]> send(String path, String token, String type, byte[] data, String key) throws Exception {
        var r = HttpRequest.newBuilder(URI.create(base + "/api/v1" + path));
        if (token != null) r.header("Authorization", "Bearer " + token);
        if (key != null) r.header("Idempotency-Key", key);
        if (data != null) r.header("Content-Type", type).POST(HttpRequest.BodyPublishers.ofByteArray(data));
        return HTTP.send(r.build(), HttpResponse.BodyHandlers.ofByteArray());
    }
    private static JsonNode json(HttpResponse<byte[]> res, int status) {
        assertEquals(status, res.statusCode(), () -> res.headers().firstValue("Content-Type").orElse("无响应类型"));
        return JSON.readTree(res.body());
    }
    private static String session(String persona) throws Exception {
        return json(send("/dev/sessions",null,"application/json",bytes("{\"persona\":\"" + persona + "\"}"),null),200)
                .get("accessToken").asText();
    }
    private static HttpResponse<byte[]> get(String path, String token) throws Exception { return send(path, token,null,null,null); }
    private static HttpResponse<byte[]> upload(String token, String key, byte[]... images) throws Exception {
        String boundary = key();
        ByteArrayOutputStream body = new ByteArrayOutputStream();
        for (byte[] image : images) {
            body.write(bytes("--" + boundary + "\r\nContent-Disposition: form-data; name=\"file\"; filename=\"opaque.bin\"\r\n"
                    + "Content-Type: application/octet-stream\r\n\r\n"));
            body.write(image);
            body.write(bytes("\r\n"));
        }
        body.write(bytes("--" + boundary + "--\r\n"));
        return send("/photos", token, "multipart/form-data; boundary=" + boundary, body.toByteArray(), key);
    }
    private static UUID newPost() {
        return db.queryForObject("""
            INSERT INTO board.post (community_id,owner_id,category,title,body,request_key) VALUES (?,?,'idle','测试帖','原帖',?) RETURNING id
            """, UUID.class, COMMUNITY, id(102), key());
    }
    private static byte[] sample(String format) throws Exception {
        var data = new ByteArrayOutputStream();
        assertTrue(ImageIO.write(new BufferedImage(640, 320, BufferedImage.TYPE_INT_RGB), format, data));
        return data.toByteArray();
    }
    private static void bind(UUID post, String photo) {
        assertEquals(1, db.update("""
            UPDATE board.post_photo SET post_id=?, sort_index=0,draft_request_key=(SELECT request_key FROM board.post WHERE id=?)
            WHERE id=?::uuid AND post_id IS NULL
            """, post, post, photo));
    }

    @Test void uploadDecodeReadAndBindingRespectScope() throws Exception {
        byte[] png = sample("png");
        String key = key();
        String photo = json(upload(seller, key, png),201).get("photoId").asText();
        assertEquals(photo, json(upload(seller, key, png),201).get("photoId").asText());
        assertEquals("IDEMPOTENCY_CONFLICT", json(upload(seller, key, sample("jpeg")),409).get("code").asText());
        String url = "/photos/" + photo;
        var thumb = get(url, seller);
        assertEquals(200, thumb.statusCode());
        assertEquals("image/jpeg", thumb.headers().firstValue("Content-Type").orElseThrow());
        String cache = thumb.headers().firstValue("Cache-Control").orElseThrow();
        assertTrue(cache.contains("private") && cache.contains("no-store"), cache);
        var decoded = ImageIO.read(new ByteArrayInputStream(thumb.body()));
        assertEquals(320, decoded.getWidth());
        assertEquals(160, decoded.getHeight());
        var original = get(url + "?variant=original", seller);
        assertEquals("image/png", original.headers().firstValue("Content-Type").orElseThrow());
        assertArrayEquals(png, original.body());
        json(get(url, buyer),404); json(get(url, null),401); json(get(url, pending),403);
        json(get(url + "?variant=invalid",seller),400);
        UUID post = newPost(); bind(post, photo);
        assertEquals(200, get(url, buyer).statusCode()); json(get(url,other),404);
        assertEquals(photo,json(upload(seller,key,png),201).get("photoId").asText());
        db.update("UPDATE board.post SET state='hidden' WHERE id=?",post);
        json(get(url,buyer),404); json(get(url,seller),404);
    }

    @Test void webpJpegLimitsAndExpiredCleanup() throws Exception {
        byte[] webp = Base64.getDecoder().decode("UklGRhoAAABXRUJQVlA4TA0AAAAvAAAAEAcQERGIiP4HAA==");
        String photo = json(upload(buyer,key(),webp),201).get("photoId").asText();
        var orig = get("/photos/" + photo + "?variant=original",buyer);
        assertEquals("image/webp", orig.headers().firstValue("Content-Type").orElseThrow());
        assertArrayEquals(webp,orig.body());
        assertNotNull(ImageIO.read(new ByteArrayInputStream(get("/photos/" + photo,buyer).body())));
        var jpeg = sample("jpeg");
        assertTrue(json(upload(buyer,key(),jpeg),201).has("photoId"));
        assertEquals("UNSUPPORTED_MEDIA_TYPE",json(upload(buyer,key(),bytes("plain text")),415).get("code").asText());
        assertEquals("PHOTO_TOO_LARGE",json(upload(buyer,key(),new byte[8 * 1024 * 1024 + 1]),413).get("code").asText());
        json(upload(buyer,key(),jpeg,jpeg),422);
        json(upload(pending,key(),jpeg),403); json(upload(null,key(),jpeg),401);
        db.update("UPDATE board.post_photo SET staged_until=created_at-interval '1 second' WHERE id=?::uuid",photo);
        json(get("/photos/" + photo,buyer),404);
        String file = db.queryForObject("SELECT object_key FROM board.post_photo WHERE id=?::uuid",String.class,photo);
        assertTrue(Files.exists(volume.resolve(file)));
        if (volume.getFileSystem().supportedFileAttributeViews().contains("posix")) {
            assertEquals("rw-------", java.nio.file.attribute.PosixFilePermissions.toString(Files.getPosixFilePermissions(volume.resolve(file))));
        }
        app.getBean(ResidentPhotos.class).cleanExpired();
        assertFalse(Files.exists(volume.resolve(file)));
        assertEquals(0, db.queryForObject("SELECT count(*) FROM board.post_photo WHERE id=?::uuid",Integer.class,photo));
    }

    @Test void commentDetailHidesPrivateFieldsAndRechecksParentAndMember() throws Exception {
        UUID post = newPost();
        UUID comment = db.queryForObject("""
            INSERT INTO board.comment (community_id,post_id,author_id,body,visibility,building,room,request_key)
            VALUES (?,?,?,'现场交接','anonymous','测试栋','测试号',?) RETURNING id
            """, UUID.class,COMMUNITY,post,id(101),key());
        String url = "/comments/" + comment;
        assertEquals("测试号",json(get(url,buyer),200).path("privateAuthor").path("room").asText());
        assertEquals("测试栋",json(get(url,seller),200).path("privateAuthor").path("building").asText());
        json(get(url,null),401); json(get(url,other),404); json(get(url,pending),403);
        db.update("UPDATE board.member SET status='approved' WHERE id=?",id(103));
        try {
            var ordinary = json(get(url,pending),200);
            assertEquals("匿名住户",ordinary.path("authorLabel").asText());
            assertFalse(ordinary.has("privateAuthor"));
            assertFalse(ordinary.toString().contains("测试号"));
            db.update("UPDATE board.comment SET visibility='legacy_private' WHERE id=?",comment);
            json(get(url,pending),404); json(get(url,seller),200);
            db.update("UPDATE board.comment SET hidden_at=now() WHERE id=?",comment);
            json(get(url,buyer),404);
            db.update("UPDATE board.comment SET hidden_at=NULL WHERE id=?",comment);
            db.update("UPDATE board.post SET state='hidden' WHERE id=?",post);
            json(get(url,seller),404);
        } finally {
            db.update("UPDATE board.member SET status='pending' WHERE id=?",id(103));
        }
    }

    @Test void runtimeSwaggerContainsPublishedOperations() throws Exception {
        var request = HttpRequest.newBuilder(URI.create(base + "/v3/api-docs/public-admin")).build();
        var spec = json(HTTP.send(request,HttpResponse.BodyHandlers.ofByteArray()),200).get("paths");
        assertEquals("uploadPrivatePhoto",spec.path("/api/v1/photos").path("post").path("operationId").asText());
        assertEquals("readPrivatePhoto",spec.path("/api/v1/photos/{id}").path("get").path("operationId").asText());
        assertEquals("getComment",spec.path("/api/v1/comments/{id}").path("get").path("operationId").asText());
    }
}
