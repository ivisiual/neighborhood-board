package com.neighborhood.board.admin;

import com.neighborhood.board.admin.AdminModels.DraftQuery;
import com.neighborhood.board.admin.AdminModels.DraftRetrieval;
import com.neighborhood.board.admin.AdminModels.KnowledgeSection;
import com.neighborhood.board.admin.AdminModels.ParsedDocument;
import com.neighborhood.board.chat.AgentClient;
import com.neighborhood.board.security.ApiException;
import com.neighborhood.board.chat.AgentSettings;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.core.env.Environment;
import org.springframework.stereotype.Component;
import org.springframework.web.context.request.RequestContextHolder;
import org.springframework.web.context.request.ServletRequestAttributes;

import java.util.List;
import java.util.UUID;

/** 未配置 Agent 时仍在进程内完成切片。开发和测试可用请求头模拟索引失败。 */
@Component
public class KnowledgeIndexer {

    static final String FAIL_HEADER = "X-Knowledge-Index";

    private final Environment environment;
    private final AgentSettings agentSettings;
    private final AgentClient agent;

    public KnowledgeIndexer(Environment environment, AgentSettings agentSettings, AgentClient agent) {
        this.environment = environment;
        this.agentSettings = agentSettings;
        this.agent = agent;
    }

    public ParsedDocument preview(String name, byte[] data) {
        if (!remoteConfigured()) {
            throw ApiException.status(503, "SERVICE_UNAVAILABLE", "未配置知识库解析服务，仍可手动填写。");
        }
        return agent.preview(name, data);
    }

    public DraftRetrieval testDraft(DraftQuery body) {
        if (!remoteConfigured()) {
            throw ApiException.status(503, "SERVICE_UNAVAILABLE", "暂未配置知识检索服务，仍可保存草稿。");
        }
        return agent.testDraft(body);
    }

    public boolean remoteConfigured() {
        return agentSettings.indexConfigured();
    }

    /** @return false when the remote index did not accept this version. Unconfigured stays local-success. */
    public boolean ensureIndexed(UUID communityId, UUID docId, int version, String title, List<KnowledgeSection> sections) {
        if (!agentSettings.indexConfigured()) {
            return true;
        }
        return agent.putKnowledge(communityId, docId, version, title, sections);
    }

    public void withdrawIndexed(UUID communityId, UUID docId, int version) {
        if (!agentSettings.indexConfigured()) {
            return;
        }
        agent.deleteKnowledge(communityId, docId, version);
    }

    public boolean failThisRequest() {
        boolean dev = false;
        for (String profile : environment.getActiveProfiles()) {
            if ("dev".equals(profile) || "test".equals(profile)) {
                dev = true;
                break;
            }
        }
        if (!dev || !(RequestContextHolder.getRequestAttributes() instanceof ServletRequestAttributes attrs)) {
            return false;
        }
        HttpServletRequest request = attrs.getRequest();
        return "fail".equalsIgnoreCase(request.getHeader(FAIL_HEADER));
    }
}
