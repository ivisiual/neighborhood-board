package com.neighborhood.board.api.admin;

import org.springframework.context.annotation.Profile;
import org.springframework.core.io.ClassPathResource;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

import java.nio.charset.StandardCharsets;

/** 仅开发和测试提供同源联调页。资源不在 static 下，生产配置不会暴露。 */
@RestController
@Profile({"dev", "test"})
public class AdminPreviewController {

    @GetMapping(value = "/admin.html", produces = "text/html;charset=UTF-8")
    public String page() throws Exception {
        return new ClassPathResource("admin-preview.html").getContentAsString(StandardCharsets.UTF_8);
    }
}
