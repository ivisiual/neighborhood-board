package com.neighborhood.board.api.member;

import com.neighborhood.board.admin.AdminModels.Photo;
import com.neighborhood.board.photo.ResidentPhotos;
import com.neighborhood.board.security.ApiException;
import com.neighborhood.board.security.MemberPrincipal;
import io.swagger.v3.oas.annotations.Operation;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.multipart.MultipartHttpServletRequest;

import java.util.UUID;

@RestController
@RequestMapping("/api/v1/photos")
public class ResidentPhotoController {
    private final ResidentPhotos photos;
    public ResidentPhotoController(ResidentPhotos photos) { this.photos = photos; }

    @Operation(operationId = "uploadPrivatePhoto")
    @PostMapping(consumes = MediaType.MULTIPART_FORM_DATA_VALUE, produces = MediaType.APPLICATION_JSON_VALUE)
    @ResponseStatus(HttpStatus.CREATED)
    public Photo upload(MultipartHttpServletRequest request, @RequestHeader("Idempotency-Key") String key,
                        @AuthenticationPrincipal MemberPrincipal actor) {
        var files = request.getMultiFileMap();
        if (files.size() != 1 || !files.containsKey("file") || files.get("file").size() != 1
                || !request.getParameterMap().isEmpty()) throw ApiException.validation();
        return photos.upload(actor, files.getFirst("file"), key);
    }

    @Operation(operationId = "readPrivatePhoto")
    @GetMapping("/{id}")
    public ResponseEntity<byte[]> read(@PathVariable UUID id, @RequestParam(defaultValue = "thumbnail") String variant,
                                       @AuthenticationPrincipal MemberPrincipal actor) {
        var image = photos.read(actor, id, variant);
        return ResponseEntity.ok().contentType(image.mediaType()).cacheControl(CacheControl.noStore().cachePrivate())
                .body(image.bytes());
    }
}
