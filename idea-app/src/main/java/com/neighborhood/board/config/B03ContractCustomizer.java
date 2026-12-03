package com.neighborhood.board.config;

import io.swagger.v3.core.util.Json;
import io.swagger.v3.core.util.Yaml;
import io.swagger.v3.oas.models.Components;
import io.swagger.v3.oas.models.OpenAPI;
import io.swagger.v3.oas.models.Operation;
import io.swagger.v3.oas.models.PathItem;
import io.swagger.v3.oas.models.Paths;
import io.swagger.v3.oas.models.media.Schema;
import org.springdoc.core.customizers.OpenApiCustomizer;

import java.io.IOException;
import java.io.InputStream;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * 已注册的 B03 接口用 classpath 里的契约覆盖认证、状态码和字段。
 * 没有对应 handler 的路径不会被补进文档。
 */
public final class B03ContractCustomizer implements OpenApiCustomizer {

    private static final Pattern REF = Pattern.compile("#/components/([A-Za-z]+)/([^\"\\s]+)");

    private final String resource;
    private final String stage;
    private final String owner;

    public B03ContractCustomizer() {
        this("/openapi/public-admin.yaml", "B03", null);
    }

    /** Copy operations of one stage from the public contract. Missing handlers are skipped. */
    public B03ContractCustomizer(String stage) {
        this("/openapi/public-admin.yaml", stage, null);
    }

    public B03ContractCustomizer(String resource, String stage, String owner) {
        this.resource = resource;
        this.stage = stage;
        this.owner = owner;
    }

    @Override
    public void customise(OpenAPI openApi) {
        OpenAPI design = readDesign();
        if (openApi.getPaths() == null) {
            openApi.setPaths(new Paths());
        }
        if (openApi.getComponents() == null) {
            openApi.setComponents(new Components());
        }
        copySecuritySchemes(openApi, design);
        Set<String> seen = new HashSet<>();
        for (Map.Entry<String, PathItem> entry : design.getPaths().entrySet()) {
            PathItem source = entry.getValue();
            if (source.readOperationsMap() == null) {
                continue;
            }
            PathItem target = openApi.getPaths().get(entry.getKey());
            for (Map.Entry<PathItem.HttpMethod, Operation> operation : source.readOperationsMap().entrySet()) {
                var extensions = operation.getValue().getExtensions();
                Object stageValue = extensions == null ? null : extensions.get("x-stage");
                if (!stage.equals(String.valueOf(stageValue))) {
                    continue;
                }
                if (owner != null && !owner.equals(String.valueOf(extensions == null ? null : extensions.get("x-owner")))) {
                    continue;
                }
                if (target == null || target.readOperationsMap() == null
                        || !target.readOperationsMap().containsKey(operation.getKey())) {
                    continue;
                }
                put(target, operation.getKey(), operation.getValue());
                walk(openApi, design, operation.getValue(), seen);
            }
        }
    }

    private static void copySecuritySchemes(OpenAPI runtime, OpenAPI design) {
        if (design.getComponents() == null || design.getComponents().getSecuritySchemes() == null) {
            return;
        }
        design.getComponents().getSecuritySchemes().forEach((name, scheme) -> {
            if (runtime.getComponents().getSecuritySchemes() == null
                    || !runtime.getComponents().getSecuritySchemes().containsKey(name)) {
                runtime.getComponents().addSecuritySchemes(name, scheme);
            }
        });
    }

    private static void walk(OpenAPI runtime, OpenAPI design, Object node, Set<String> seen) {
        if (node == null) {
            return;
        }
        String json;
        try {
            json = Json.mapper().writeValueAsString(node);
        } catch (RuntimeException ex) {
            throw new IllegalStateException("无法展开契约引用", ex);
        }
        Matcher matcher = REF.matcher(json);
        while (matcher.find()) {
            String ref = matcher.group(0);
            if (!seen.add(ref)) {
                continue;
            }
            walk(runtime, design, copyRef(runtime, design, matcher.group(1), matcher.group(2)), seen);
        }
    }

    private static Object copyRef(OpenAPI runtime, OpenAPI design, String kind, String name) {
        String decoded = name.replace("~1", "/").replace("~0", "~");
        Components from = design.getComponents();
        Components to = runtime.getComponents();
        return switch (kind) {
            case "schemas" -> copy(from.getSchemas(), decoded, to.getSchemas(), to::addSchemas);
            case "responses" -> copy(from.getResponses(), decoded, to.getResponses(), to::addResponses);
            case "parameters" -> copy(from.getParameters(), decoded, to.getParameters(), to::addParameters);
            case "requestBodies" -> copy(from.getRequestBodies(), decoded, to.getRequestBodies(), to::addRequestBodies);
            case "headers" -> copy(from.getHeaders(), decoded, to.getHeaders(), to::addHeaders);
            case "examples" -> copy(from.getExamples(), decoded, to.getExamples(), to::addExamples);
            default -> throw new IllegalStateException("未支持的契约引用 " + kind + "/" + decoded);
        };
    }

    private static <T> T copy(Map<String, T> source, String name, Map<String, T> existing,
                              java.util.function.BiConsumer<String, T> add) {
        if (source == null || !source.containsKey(name)) {
            throw new IllegalStateException("契约引用不存在 " + name);
        }
        T value = source.get(name);
        if (value instanceof Schema<?> schema) {
            omitImpliedObjectType(schema);
        }
        add.accept(name, value);
        return value;
    }

    /** 设计文件里只写 required 的 anyOf 分支，不带 type。解析器会补上 object，比对时算差异。 */
    private static void omitImpliedObjectType(Schema<?> schema) {
        if (schema.getAnyOf() != null) {
            for (Schema item : schema.getAnyOf()) {
                if (item.getProperties() == null && item.get$ref() == null && item.getItems() == null) {
                    item.setType(null);
                }
                omitImpliedObjectType(item);
            }
        }
        if (schema.getProperties() != null) {
            for (Object nested : schema.getProperties().values()) {
                if (nested instanceof Schema<?> child) {
                    omitImpliedObjectType(child);
                }
            }
        }
    }

    private static void put(PathItem item, PathItem.HttpMethod method, Operation operation) {
        switch (method) {
            case GET -> item.setGet(operation);
            case POST -> item.setPost(operation);
            case PUT -> item.setPut(operation);
            case PATCH -> item.setPatch(operation);
            case DELETE -> item.setDelete(operation);
            case HEAD -> item.setHead(operation);
            case OPTIONS -> item.setOptions(operation);
            case TRACE -> item.setTrace(operation);
        }
    }

    private OpenAPI readDesign() {
        try (InputStream in = B03ContractCustomizer.class.getResourceAsStream(resource)) {
            if (in == null) {
                throw new IllegalStateException("classpath 缺少 " + resource);
            }
            return Yaml.mapper().readValue(in, OpenAPI.class);
        } catch (IOException ex) {
            throw new IllegalStateException("无法读取 classpath:" + resource, ex);
        }
    }
}
