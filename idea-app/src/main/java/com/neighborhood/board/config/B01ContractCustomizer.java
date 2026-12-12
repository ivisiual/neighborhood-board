package com.neighborhood.board.config;

import io.swagger.v3.oas.models.Components;
import io.swagger.v3.oas.models.OpenAPI;
import io.swagger.v3.oas.models.Operation;
import io.swagger.v3.oas.models.PathItem;
import io.swagger.v3.oas.models.Paths;
import io.swagger.v3.oas.models.media.Content;
import io.swagger.v3.oas.models.media.MediaType;
import io.swagger.v3.oas.models.media.Schema;
import io.swagger.v3.oas.models.parameters.Parameter;
import io.swagger.v3.oas.models.parameters.RequestBody;
import io.swagger.v3.oas.models.responses.ApiResponse;
import io.swagger.v3.oas.models.responses.ApiResponses;
import io.swagger.v3.oas.models.security.SecurityRequirement;
import io.swagger.v3.oas.models.security.SecurityScheme;
import org.springdoc.core.customizers.OpenApiCustomizer;

import java.math.BigDecimal;
import java.util.List;

/**
 * 公开分组里的 B01 操作按设计契约发布，避免生成器改写类型、空安全和必填字段。
 */
public final class B01ContractCustomizer implements OpenApiCustomizer {

    @Override
    public void customise(OpenAPI openApi) {
        openApi.setOpenapi("3.0.3");
        if (openApi.getComponents() == null) {
            openApi.setComponents(new Components());
        }
        openApi.getComponents().addSecuritySchemes("MemberBearer", new SecurityScheme()
                .type(SecurityScheme.Type.HTTP)
                .scheme("bearer")
                .description("Java 签发的住户凭据。每次从数据库复查资格与小区。"));
        openApi.setSecurity(null);
        addSchemas(openApi.getComponents());
        if (openApi.getPaths() == null) {
            openApi.setPaths(new Paths());
        }
        openApi.getPaths().addPathItem("/actuator/health/readiness", readiness());
        openApi.getPaths().addPathItem("/api/v1/dev/sessions", devSession());
        openApi.getPaths().addPathItem("/api/v1/me", me());
        openApi.getPaths().addPathItem("/api/v1/offers", offers());
    }

    private static void addSchemas(Components components) {
        components.addSchemas("Ready", object("status").addProperty("status", enumeration("UP")));
        components.addSchemas("NotReady", object("status").addProperty("status", enumeration("DOWN", "OUT_OF_SERVICE")));
        components.addSchemas("Error", object("code", "message", "traceId")
                .addProperty("code", string(1, 64))
                .addProperty("message", string(1, 300))
                .addProperty("traceId", string(1, 96)));
        components.addSchemas("DevSessionInput", object("persona")
                .addProperty("persona", enumeration("approved", "seller", "pending", "revoked", "other")));
        components.addSchemas("Session", object("accessToken", "tokenType", "expiresAt")
                .addProperty("accessToken", string(1, 4096))
                .addProperty("tokenType", enumeration("Bearer"))
                .addProperty("expiresAt", dateTime()));
        Schema<?> nickname = string(1, 64);
        nickname.setNullable(true);
        Schema<?> memberId = uuid();
        memberId.setNullable(true);
        components.addSchemas("Me", object("memberId", "communityId", "status", "nickname", "allowedActions")
                .addProperty("memberId", memberId)
                .addProperty("communityId", uuid())
                .addProperty("status", enumeration("new", "pending", "approved", "rejected", "revoked"))
                .addProperty("nickname", nickname)
                .addProperty("allowedActions", array(string(1, 64), null, null)));
        Schema<?> cursor = string(1, 1024);
        cursor.setNullable(true);
        components.addSchemas("Offer", offerSchema());
        components.addSchemas("OfferPage", object("items", "nextCursor")
                .addProperty("items", array(ref("Offer"), null, null))
                .addProperty("nextCursor", cursor));
    }

    private static Schema<?> offerSchema() {
        Schema<?> slots = enumeration("lunch", "dinner");
        return object("offerId", "title", "unitPriceFen", "remainingQty", "serviceDate", "slots", "cutoffAt", "termsVersion", "pickupNote")
                .addProperty("offerId", uuid())
                .addProperty("title", string(1, 100))
                .addProperty("unitPriceFen", integer("int32", "0", null))
                .addProperty("remainingQty", integer("int32", "0", null))
                .addProperty("serviceDate", date())
                .addProperty("slots", array(slots, 1, 2))
                .addProperty("cutoffAt", dateTime())
                .addProperty("termsVersion", integer("int64", "1", null))
                .addProperty("pickupNote", string(1, 240));
    }

    private static PathItem readiness() {
        Operation operation = new Operation()
                .operationId("readiness")
                .security(List.of())
                .responses(new ApiResponses()
                        .addApiResponse("200", json("返回当前结果。", ref("Ready")))
                        .addApiResponse("503", json("数据库暂不可达；连接恢复后返回 UP。", ref("NotReady"))));
        return new PathItem().get(operation);
    }

    private static PathItem devSession() {
        Operation operation = new Operation()
                .operationId("createDevSession")
                .security(List.of())
                .requestBody(new RequestBody().required(true).content(jsonContent(ref("DevSessionInput"))))
                .responses(new ApiResponses()
                        .addApiResponse("200", json("返回当前结果。", ref("Session")))
                        .addApiResponse("400", error("请求格式、筛选区间或游标无效。"))
                        .addApiResponse("403", error("仅允许本机直连。"))
                        .addApiResponse("404", error("对象不存在、跨小区或调用人不可见。"))
                        .addApiResponse("422", error("字段、枚举、条件依赖或业务选择无效。")));
        return new PathItem().post(operation);
    }

    private static PathItem me() {
        Operation operation = secured("getMe")
                .responses(new ApiResponses()
                        .addApiResponse("200", json("返回当前结果。", ref("Me")))
                        .addApiResponse("401", error("凭据缺失、无效、过期或账号会话失效。")));
        return new PathItem().get(operation);
    }

    private static PathItem offers() {
        Operation operation = secured("listOffers")
                .parameters(List.of(
                        query("serviceDate", date()),
                        query("slot", enumeration("lunch", "dinner")),
                        query("q", string(1, 120)),
                        query("cursor", string(1, 1024)),
                        query("limit", integer("int32", "1", "100"))))
                .responses(new ApiResponses()
                        .addApiResponse("200", json("返回当前结果。", ref("OfferPage")))
                        .addApiResponse("400", error("请求格式、筛选区间或游标无效。"))
                        .addApiResponse("401", error("凭据缺失、无效、过期或账号会话失效。"))
                        .addApiResponse("403", error("本区资格、操作权限、CSRF 或功能开关未通过。")));
        return new PathItem().get(operation);
    }

    private static Operation secured(String operationId) {
        return new Operation()
                .operationId(operationId)
                .security(List.of(new SecurityRequirement().addList("MemberBearer")));
    }

    private static Parameter query(String name, Schema<?> schema) {
        return new Parameter().name(name).in("query").required(false).schema(schema);
    }

    private static ApiResponse json(String description, Schema<?> schema) {
        return new ApiResponse().description(description).content(jsonContent(schema));
    }

    private static ApiResponse error(String description) {
        return json(description, ref("Error"));
    }

    private static Content jsonContent(Schema<?> schema) {
        return new Content().addMediaType("application/json", new MediaType().schema(schema));
    }

    private static Schema<?> ref(String name) {
        Schema<?> schema = new Schema<>();
        schema.set$ref("#/components/schemas/" + name);
        return schema;
    }

    private static Schema<?> object(String... required) {
        Schema<?> schema = new Schema<>();
        schema.setType("object");
        schema.setRequired(List.of(required));
        return schema;
    }

    private static Schema<?> string(Integer min, Integer max) {
        Schema<?> schema = new Schema<>();
        schema.setType("string");
        if (min != null) {
            schema.setMinLength(min);
        }
        if (max != null) {
            schema.setMaxLength(max);
        }
        return schema;
    }

    private static Schema<?> uuid() {
        Schema<?> schema = string(null, null);
        schema.setFormat("uuid");
        return schema;
    }

    private static Schema<?> date() {
        Schema<?> schema = string(null, null);
        schema.setFormat("date");
        return schema;
    }

    private static Schema<?> dateTime() {
        Schema<?> schema = string(null, null);
        schema.setFormat("date-time");
        return schema;
    }

    private static Schema<?> enumeration(String... values) {
        Schema<String> schema = new Schema<>();
        schema.setType("string");
        schema.setEnum(List.of(values));
        return schema;
    }

    private static Schema<?> integer(String format, String minimum, String maximum) {
        Schema<?> schema = new Schema<>();
        schema.setType("integer");
        schema.setFormat(format);
        if (minimum != null) {
            schema.setMinimum(new BigDecimal(minimum));
        }
        if (maximum != null) {
            schema.setMaximum(new BigDecimal(maximum));
        }
        return schema;
    }

    private static Schema<?> array(Schema<?> items, Integer min, Integer max) {
        Schema<?> schema = new Schema<>();
        schema.setType("array");
        schema.setItems(items);
        if (min != null) {
            schema.setMinItems(min);
        }
        if (max != null) {
            schema.setMaxItems(max);
        }
        return schema;
    }
}
