package com.neighborhood.board.chat;

import com.neighborhood.board.admin.AdminModels.KnowledgeSection;
import com.neighborhood.board.community.MemberRepository;
import com.neighborhood.board.community.MemberRow;
import com.neighborhood.board.security.ApiException;
import org.springframework.jdbc.core.namedparam.MapSqlParameterSource;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.stereotype.Service;

import java.sql.Types;
import java.util.List;
import java.util.UUID;

@Service
public class PublishedKnowledgeService {

    private final MemberRepository members;
    private final NamedParameterJdbcTemplate jdbc;

    public PublishedKnowledgeService(MemberRepository members, NamedParameterJdbcTemplate jdbc) {
        this.members = members;
        this.jdbc = jdbc;
    }

    public PublishedKnowledge read(UUID memberId, UUID docId, long revision) {
        MemberRow member = members.findById(memberId).orElseThrow(ApiException::notFound);
        if (!"approved".equals(member.status())) {
            throw switch (member.status()) {
                case "pending" -> ApiException.forbidden("MEMBER_PENDING", "住宅申请待审核");
                case "revoked" -> ApiException.forbidden("MEMBER_REVOKED", "当前成员资格已撤销");
                default -> ApiException.forbidden("FORBIDDEN", "缺少所需权限");
            };
        }
        if (revision < 1) {
            throw ApiException.notFound();
        }
        var params = new MapSqlParameterSource()
                .addValue("communityId", member.communityId(), Types.OTHER)
                .addValue("docId", docId, Types.OTHER)
                .addValue("revision", revision);
        var rows = jdbc.query("""
                SELECT v.title
                  FROM board.knowledge_doc d
                  JOIN board.knowledge_version v
                    ON v.community_id = d.community_id AND v.doc_id = d.id AND v.version = d.published_version
                 WHERE d.community_id = :communityId AND d.id = :docId
                   AND d.audience = 'resident' AND d.withdrawn_at IS NULL
                   AND d.published_version = :revision
                """, params, (rs, row) -> rs.getString("title"));
        if (rows.isEmpty()) {
            throw ApiException.notFound();
        }
        List<KnowledgeSection> sections = jdbc.query("""
                SELECT section, content FROM board.knowledge_chunk
                 WHERE community_id = :communityId AND doc_id = :docId AND version = :revision
                 ORDER BY ordinal
                """, params, (rs, row) -> new KnowledgeSection(rs.getString("section"), rs.getString("content")));
        return new PublishedKnowledge(docId, revision, rows.get(0), sections);
    }

    public record PublishedKnowledge(UUID docId, long version, String title, List<KnowledgeSection> sections) {
    }
}
