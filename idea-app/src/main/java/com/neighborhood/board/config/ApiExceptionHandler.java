package com.neighborhood.board.config;

import com.neighborhood.board.api.ErrorBody;
import com.neighborhood.board.security.ApiException;
import org.slf4j.MDC;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.HttpMediaTypeNotSupportedException;
import org.springframework.web.multipart.MaxUploadSizeExceededException;
import org.springframework.web.bind.MissingRequestHeaderException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.method.annotation.MethodArgumentTypeMismatchException;

@RestControllerAdvice
public class ApiExceptionHandler {

    @ExceptionHandler(ApiException.class)
    ResponseEntity<ErrorBody> api(ApiException ex) {
        ResponseEntity.BodyBuilder response = ResponseEntity.status(ex.status());
        if (ex.retryAfterSeconds() != null) {
            response.header(HttpHeaders.RETRY_AFTER, Integer.toString(ex.retryAfterSeconds()));
        }
        return response.contentType(MediaType.APPLICATION_JSON).body(body(ex.status() == 0 ? "" : ex.code(), ex.getMessage()));
    }

    @ExceptionHandler(MaxUploadSizeExceededException.class)
    ResponseEntity<ErrorBody> uploadTooLarge(MaxUploadSizeExceededException ex) {
        return error(413, "PHOTO_TOO_LARGE", "图片超过上传上限。");
    }

    @ExceptionHandler(HttpMediaTypeNotSupportedException.class)
    ResponseEntity<ErrorBody> unsupportedMedia(HttpMediaTypeNotSupportedException ex) {
        return error(415, "UNSUPPORTED_MEDIA_TYPE", "文件格式不支持。");
    }

    @ExceptionHandler(MethodArgumentNotValidException.class)
    ResponseEntity<ErrorBody> invalid(MethodArgumentNotValidException ex) {
        return error(422, "VALIDATION_ERROR", "字段、枚举、条件依赖或业务选择无效。");
    }

    @ExceptionHandler(HttpMessageNotReadableException.class)
    ResponseEntity<ErrorBody> unreadable(HttpMessageNotReadableException ex) {
        if (isParseError(ex)) {
            return error(400, "INVALID_REQUEST", "请求格式、筛选区间或游标无效。");
        }
        return error(422, "VALIDATION_ERROR", "字段、枚举、条件依赖或业务选择无效。");
    }

    @ExceptionHandler(MethodArgumentTypeMismatchException.class)
    ResponseEntity<ErrorBody> typeMismatch(MethodArgumentTypeMismatchException ex) {
        return error(400, "INVALID_REQUEST", "请求格式、筛选区间或游标无效。");
    }

    @ExceptionHandler(MissingRequestHeaderException.class)
    ResponseEntity<ErrorBody> missingHeader(MissingRequestHeaderException ex) {
        return error(400, "INVALID_REQUEST", "请求格式、筛选区间或游标无效。");
    }

    private static ResponseEntity<ErrorBody> error(int status, String code, String message) {
        return ResponseEntity.status(status).contentType(MediaType.APPLICATION_JSON).body(body(code, message));
    }

    private static ErrorBody body(String code, String message) {
        String traceId = MDC.get("traceId");
        if (traceId == null || traceId.isBlank()) {
            traceId = "missing-trace";
        }
        return new ErrorBody(code, message, traceId);
    }

    private static boolean isParseError(Throwable error) {
        for (Throwable current = error; current != null; current = current.getCause()) {
            String name = current.getClass().getName();
            if (name.contains("StreamReadException") || name.contains("JsonParseException")) {
                return true;
            }
        }
        String message = error.getMessage() == null ? "" : error.getMessage();
        return message.contains("Required request body is missing") || message.contains("JSON parse error");
    }
}
