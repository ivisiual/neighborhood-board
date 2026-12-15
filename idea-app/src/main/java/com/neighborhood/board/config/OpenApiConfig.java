package com.neighborhood.board.config;

import io.swagger.v3.oas.models.OpenAPI;
import io.swagger.v3.oas.models.info.Info;
import io.swagger.v3.oas.models.servers.Server;
import org.springdoc.core.models.GroupedOpenApi;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.context.annotation.Profile;

import java.util.List;

@Configuration
@Profile({"dev", "test"})
public class OpenApiConfig {

    @Bean
    OpenAPI boardOpenApi() {
        return new OpenAPI()
                .info(new Info()
                        .title("邻里集 · 住户、Web 运营台与运行状态")
                        .version("1.2.0")
                        .description("设计与联调契约。x-stage 标明验收阶段。金额为人民币分，时刻使用 RFC 3339 偏移。"))
                .servers(List.of(new Server().url("/").description("Swagger UI 所在同源服务")));
    }

    @Bean
    GroupedOpenApi publicAdmin() {
        return GroupedOpenApi.builder()
                .group("public-admin")
                .displayName("住户、Web 运营台与运行状态")
                .pathsToMatch("/api/v1/**", "/actuator/health/readiness")
                .pathsToExclude("/admin.html")
                .packagesToScan("com.neighborhood.board.api.member", "com.neighborhood.board.api.admin")
                .addOpenApiCustomizer(new B01ContractCustomizer())
                .addOpenApiCustomizer(new B03ContractCustomizer("B02"))
                .addOpenApiCustomizer(new B03ContractCustomizer())
                .addOpenApiCustomizer(new B03ContractCustomizer("I01"))
                .addOpenApiCustomizer(new B03ContractCustomizer("CHAT_STREAM"))
                .addOpenApiCustomizer(new B03ContractCustomizer("WX"))
                .build();
    }

    @Bean
    GroupedOpenApi internal() {
        return GroupedOpenApi.builder()
                .group("internal")
                .displayName("Java / Python 内网协作")
                .pathsToMatch("/internal/**")
                .packagesToScan("com.neighborhood.board.api.internal")
                .addOpenApiCustomizer(new B03ContractCustomizer("/openapi/internal.yaml", "I01", "java"))
                .addOpenApiCustomizer(new B03ContractCustomizer("/openapi/internal.yaml", "MENU_HISTORY", "java"))
                .build();
    }
}
