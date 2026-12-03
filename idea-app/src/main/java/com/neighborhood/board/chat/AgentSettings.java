package com.neighborhood.board.chat;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import java.net.URI;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Locale;
import java.util.Optional;

/** Lazy agent wiring. Empty values keep B01–B03 bootable and make chat return 503. */
@Component
public class AgentSettings {

    private final String baseUrl;
    private final String serviceToken;
    private final String indexToken;
    private final String javaServiceToken;
    private final String issuer;
    private final String agentAudience;
    private final String toolsAudience;
    private final String privateKeyFile;
    private final int ttlSeconds;

    public AgentSettings(
            @Value("${app.agent.base-url:}") String baseUrl,
            @Value("${app.agent.service-token:}") String serviceToken,
            @Value("${app.agent.index-token:}") String indexToken,
            @Value("${app.agent.java-service-token:}") String javaServiceToken,
            @Value("${app.delegation.issuer:neighborhood-board}") String issuer,
            @Value("${app.delegation.agent-audience:neighborhood-agent}") String agentAudience,
            @Value("${app.delegation.tools-audience:neighborhood-java-tools}") String toolsAudience,
            @Value("${app.delegation.private-key-file:}") String privateKeyFile,
            @Value("${app.delegation.ttl-seconds:90}") int ttlSeconds) {
        this.baseUrl = baseUrl == null ? "" : baseUrl.trim();
        this.serviceToken = serviceToken == null ? "" : serviceToken.trim();
        this.indexToken = indexToken == null ? "" : indexToken.trim();
        this.javaServiceToken = javaServiceToken == null ? "" : javaServiceToken.trim();
        this.issuer = issuer == null ? "" : issuer.trim();
        this.agentAudience = agentAudience == null ? "" : agentAudience.trim();
        this.toolsAudience = toolsAudience == null ? "" : toolsAudience.trim();
        this.privateKeyFile = privateKeyFile == null ? "" : privateKeyFile.trim();
        this.ttlSeconds = ttlSeconds;
    }

    public String serviceToken() {
        return serviceToken;
    }

    public String indexToken() {
        return indexToken;
    }

    public String javaServiceToken() {
        return javaServiceToken;
    }

    public String issuer() {
        return issuer;
    }

    public String agentAudience() {
        return agentAudience;
    }

    public String toolsAudience() {
        return toolsAudience;
    }

    public String privateKeyFile() {
        return privateKeyFile;
    }

    public int ttlSeconds() {
        return ttlSeconds;
    }

    public boolean turnConfigured() {
        return origin().isPresent()
                && credential(serviceToken)
                && credential(javaServiceToken)
                && !serviceToken.equals(javaServiceToken)
                && !issuer.isBlank()
                && !agentAudience.isBlank()
                && !toolsAudience.isBlank()
                && ttlSeconds >= 30
                && ttlSeconds <= 300
                && keyFileExists();
    }

    public boolean indexConfigured() {
        return origin().isPresent()
                && credential(indexToken)
                && credential(serviceToken)
                && !indexToken.equals(serviceToken)
                && !indexToken.equals(javaServiceToken);
    }

    public boolean javaToolsReady() {
        return credential(javaServiceToken) && keyFileExists() && !issuer.isBlank() && !toolsAudience.isBlank();
    }

    public Optional<URI> origin() {
        if (baseUrl.isBlank()) {
            return Optional.empty();
        }
        URI uri;
        try {
            uri = URI.create(baseUrl);
        } catch (IllegalArgumentException ex) {
            return Optional.empty();
        }
        if (uri.getUserInfo() != null || uri.getRawQuery() != null || uri.getRawFragment() != null) {
            return Optional.empty();
        }
        String scheme = uri.getScheme() == null ? "" : uri.getScheme().toLowerCase(Locale.ROOT);
        String host = uri.getHost();
        if (host == null) {
            return Optional.empty();
        }
        boolean loopback = "localhost".equalsIgnoreCase(host) || "127.0.0.1".equals(host) || "::1".equals(host);
        if (!"https".equals(scheme) && !("http".equals(scheme) && loopback)) {
            return Optional.empty();
        }
        String path = uri.getPath();
        if (path != null && !path.isEmpty() && !"/".equals(path)) {
            return Optional.empty();
        }
        return Optional.of(uri);
    }

    private boolean keyFileExists() {
        return !privateKeyFile.isBlank() && Files.isRegularFile(Path.of(privateKeyFile));
    }

    private static boolean credential(String value) {
        return value.length() >= 16 && value.chars().allMatch(ch -> ch > 32 && ch < 127);
    }
}
