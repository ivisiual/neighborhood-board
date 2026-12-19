package com.neighborhood.board.api.admin;

import com.neighborhood.board.admin.AdminModels.Audit;
import com.neighborhood.board.admin.AdminModels.DictCreate;
import com.neighborhood.board.admin.AdminModels.DictEdit;
import com.neighborhood.board.admin.AdminModels.DictionaryItem;
import com.neighborhood.board.admin.AdminModels.EventMetrics;
import com.neighborhood.board.admin.AdminModels.FeatureFlag;
import com.neighborhood.board.admin.AdminModels.FlagEdit;
import com.neighborhood.board.admin.AdminModels.ItemPage;
import com.neighborhood.board.admin.AdminModels.Knowledge;
import com.neighborhood.board.admin.AdminModels.KnowledgePreview;
import com.neighborhood.board.admin.AdminModels.DraftQuery;
import com.neighborhood.board.admin.AdminModels.DraftRetrieval;
import org.springframework.web.multipart.MultipartFile;
import com.neighborhood.board.admin.AdminModels.KnowledgeEdit;
import com.neighborhood.board.admin.AdminModels.KnowledgeWrite;
import com.neighborhood.board.admin.AdminModels.Metrics;
import com.neighborhood.board.admin.AdminModels.OrderLedger;
import com.neighborhood.board.admin.AdminModels.VersionRequest;
import com.neighborhood.board.admin.AdminService;
import com.neighborhood.board.security.AdminPrincipal;
import io.swagger.v3.oas.annotations.Operation;
import jakarta.validation.Valid;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;

import java.util.UUID;

@RestController
public class AdminSetupController {

    private final AdminService admins;

    public AdminSetupController(AdminService admins) {
        this.admins = admins;
    }

    @Operation(operationId = "listFeatureFlags")
    @GetMapping(value = "/api/v1/admin/feature-flags", produces = MediaType.APPLICATION_JSON_VALUE)
    public ItemPage<FeatureFlag> flags(@RequestParam(required = false) String cursor,
                                       @RequestParam(required = false) Integer limit,
                                       @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.flags(AdminHttp.actor(principal), cursor, limit);
    }

    @Operation(operationId = "updateFeatureFlag")
    @PatchMapping(value = "/api/v1/admin/feature-flags/{code}", produces = MediaType.APPLICATION_JSON_VALUE)
    public FeatureFlag updateFlag(@PathVariable String code, @RequestHeader("Idempotency-Key") String requestKey,
                                  @Valid @RequestBody FlagEdit body,
                                  @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.updateFlag(AdminHttp.actor(principal), code, body, requestKey);
    }

    @Operation(operationId = "listDictionaryItems")
    @GetMapping(value = "/api/v1/admin/dictionaries/{type}/items", produces = MediaType.APPLICATION_JSON_VALUE)
    public ItemPage<DictionaryItem> dictionary(@PathVariable String type,
                                               @RequestParam(required = false) Boolean enabled,
                                               @RequestParam(name = "q", required = false) String query,
                                               @RequestParam(required = false) String cursor,
                                               @RequestParam(required = false) Integer limit,
                                               @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.dictionary(AdminHttp.actor(principal), type, enabled, query, cursor, limit);
    }

    @Operation(operationId = "createDictionaryItem")
    @PostMapping(value = "/api/v1/admin/dictionaries/{type}/items", produces = MediaType.APPLICATION_JSON_VALUE)
    @ResponseStatus(HttpStatus.CREATED)
    public DictionaryItem createDict(@PathVariable String type, @RequestHeader("Idempotency-Key") String requestKey,
                                     @Valid @RequestBody DictCreate body,
                                     @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.createDict(AdminHttp.actor(principal), type, body, requestKey);
    }

    @Operation(operationId = "updateDictionaryItem")
    @PatchMapping(value = "/api/v1/admin/dictionaries/{type}/items/{id}", produces = MediaType.APPLICATION_JSON_VALUE)
    public DictionaryItem updateDict(@PathVariable String type, @PathVariable UUID id,
                                     @RequestHeader("Idempotency-Key") String requestKey,
                                     @Valid @RequestBody DictEdit body,
                                     @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.updateDict(AdminHttp.actor(principal), type, id, body, requestKey);
    }

    @Operation(operationId = "listAdminFormOptions")
    @GetMapping(value = "/api/v1/admin/form-options/{type}", produces = MediaType.APPLICATION_JSON_VALUE)
    public ItemPage<DictionaryItem> formOptions(@PathVariable String type,
                                                @RequestParam(required = false) String cursor,
                                                @RequestParam(required = false) Integer limit,
                                                @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.formOptions(AdminHttp.actor(principal), type, cursor, limit);
    }

    @Operation(operationId = "listKnowledge")
    @GetMapping(value = "/api/v1/admin/knowledge", produces = MediaType.APPLICATION_JSON_VALUE)
    public ItemPage<Knowledge> knowledge(@RequestParam(required = false) String status,
                                         @RequestParam(name = "q", required = false) String query,
                                         @RequestParam(required = false) String cursor,
                                         @RequestParam(required = false) Integer limit,
                                         @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.knowledgeList(AdminHttp.actor(principal), status, query, cursor, limit);
    }

    @Operation(operationId = "previewKnowledgeFile")
    @PostMapping(value = "/api/v1/admin/knowledge/preview", consumes = MediaType.MULTIPART_FORM_DATA_VALUE,
            produces = MediaType.APPLICATION_JSON_VALUE)
    public KnowledgePreview previewKnowledge(@RequestParam("file") MultipartFile file,
                                             @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.previewKnowledge(AdminHttp.actor(principal), file);
    }

    @Operation(operationId = "testKnowledgeDraft")
    @PostMapping(value = "/api/v1/admin/knowledge/test", produces = MediaType.APPLICATION_JSON_VALUE)
    public DraftRetrieval testKnowledgeDraft(@Valid @RequestBody DraftQuery body,
                                              @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.testKnowledgeDraft(AdminHttp.actor(principal), body);
    }

    @Operation(operationId = "createKnowledge")
    @PostMapping(value = "/api/v1/admin/knowledge", produces = MediaType.APPLICATION_JSON_VALUE)
    @ResponseStatus(HttpStatus.CREATED)
    public Knowledge createKnowledge(@RequestHeader("Idempotency-Key") String requestKey,
                                     @Valid @RequestBody KnowledgeWrite body,
                                     @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.createKnowledge(AdminHttp.actor(principal), body, requestKey);
    }

    @Operation(operationId = "getKnowledge")
    @GetMapping(value = "/api/v1/admin/knowledge/{id}", produces = MediaType.APPLICATION_JSON_VALUE)
    public Knowledge knowledge(@PathVariable UUID id, @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.knowledge(AdminHttp.actor(principal), id);
    }

    @Operation(operationId = "editKnowledge")
    @PatchMapping(value = "/api/v1/admin/knowledge/{id}", produces = MediaType.APPLICATION_JSON_VALUE)
    public Knowledge editKnowledge(@PathVariable UUID id, @RequestHeader("Idempotency-Key") String requestKey,
                                   @Valid @RequestBody KnowledgeEdit body,
                                   @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.editKnowledge(AdminHttp.actor(principal), id, body, requestKey);
    }

    @Operation(operationId = "publishKnowledge")
    @PostMapping(value = "/api/v1/admin/knowledge/{id}/publish", produces = MediaType.APPLICATION_JSON_VALUE)
    @ResponseStatus(HttpStatus.ACCEPTED)
    public Knowledge publish(@PathVariable UUID id, @RequestHeader("Idempotency-Key") String requestKey,
                             @Valid @RequestBody VersionRequest body,
                             @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.publish(AdminHttp.actor(principal), id, body.version(), requestKey);
    }

    @Operation(operationId = "retryKnowledge")
    @PostMapping(value = "/api/v1/admin/knowledge/{id}/retry", produces = MediaType.APPLICATION_JSON_VALUE)
    @ResponseStatus(HttpStatus.ACCEPTED)
    public Knowledge retry(@PathVariable UUID id, @RequestHeader("Idempotency-Key") String requestKey,
                           @Valid @RequestBody VersionRequest body,
                           @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.retry(AdminHttp.actor(principal), id, body.version(), requestKey);
    }

    @Operation(operationId = "withdrawKnowledge")
    @PostMapping(value = "/api/v1/admin/knowledge/{id}/withdraw", produces = MediaType.APPLICATION_JSON_VALUE)
    public Knowledge withdraw(@PathVariable UUID id, @RequestHeader("Idempotency-Key") String requestKey,
                              @Valid @RequestBody VersionRequest body,
                              @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.withdraw(AdminHttp.actor(principal), id, body.version(), requestKey);
    }

    @Operation(operationId = "getMetrics")
    @GetMapping(value = "/api/v1/admin/metrics", produces = MediaType.APPLICATION_JSON_VALUE)
    public Metrics metrics(@RequestParam(required = false) String from, @RequestParam(required = false) String to,
                           @RequestParam(required = false) String source,
                           @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.metrics(AdminHttp.actor(principal), from, to, source);
    }

    @Operation(operationId = "getOrderLedger", summary = "按下单日和履约状态对账，金额单位为分")
    @GetMapping(value = "/api/v1/admin/metrics/order-ledger", produces = MediaType.APPLICATION_JSON_VALUE)
    public OrderLedger ledger(@RequestParam(required = false) String from, @RequestParam(required = false) String to,
                              @RequestParam(required = false) String source,
                              @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.orderLedger(AdminHttp.actor(principal), from, to, source);
    }

    @Operation(operationId = "getEventMetrics")
    @GetMapping(value = "/api/v1/admin/metrics/events", produces = MediaType.APPLICATION_JSON_VALUE)
    public EventMetrics events(@RequestParam(required = false) String from, @RequestParam(required = false) String to,
                               @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.events(AdminHttp.actor(principal), from, to);
    }

    @Operation(operationId = "listAudit")
    @GetMapping(value = "/api/v1/admin/audit", produces = MediaType.APPLICATION_JSON_VALUE)
    public ItemPage<Audit> audits(@RequestParam(required = false) String actorId,
                                  @RequestParam(required = false) String objectType,
                                  @RequestParam(required = false) String objectId,
                                  @RequestParam(required = false) String action,
                                  @RequestParam(required = false) String from,
                                  @RequestParam(required = false) String to,
                                  @RequestParam(required = false) String cursor,
                                  @RequestParam(required = false) Integer limit,
                                  @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.audits(AdminHttp.actor(principal), actorId, objectType, objectId, action, from, to, cursor, limit);
    }
}
