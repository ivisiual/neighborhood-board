window.neighborhoodContracts = {
  "public-admin": {
    "openapi": "3.0.3",
    "info": {
      "title": "邻里集 · 住户、Web 运营台与运行状态",
      "version": "1.2.0",
      "description": "设计与联调契约。x-stage 标明验收阶段，x-owner 区分提供服务的系统。金额为人民币分，时刻使用 RFC 3339 偏移。"
    },
    "servers": [
      {
        "url": "/",
        "description": "Swagger UI 所在同源服务"
      }
    ],
    "tags": [
      {
        "name": "运行状态"
      },
      {
        "name": "住户会话"
      },
      {
        "name": "餐食"
      },
      {
        "name": "社区"
      },
      {
        "name": "留言"
      },
      {
        "name": "私有图片"
      },
      {
        "name": "预订"
      },
      {
        "name": "订单"
      },
      {
        "name": "智能客服"
      },
      {
        "name": "埋点"
      },
      {
        "name": "后台会话"
      },
      {
        "name": "权限管理"
      },
      {
        "name": "订单管理"
      },
      {
        "name": "住户管理"
      },
      {
        "name": "帖子管理"
      },
      {
        "name": "留言管理"
      },
      {
        "name": "功能管理"
      },
      {
        "name": "数据字典"
      },
      {
        "name": "客服知识"
      },
      {
        "name": "运营看板"
      },
      {
        "name": "埋点分析"
      },
      {
        "name": "操作审计"
      }
    ],
    "paths": {
      "/actuator/health/readiness": {
        "get": {
          "operationId": "readiness",
          "summary": "数据库就绪探针",
          "tags": [
            "运行状态"
          ],
          "x-stage": "B01",
          "x-owner": "java",
          "security": [],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Ready"
                  },
                  "example": {
                    "status": "UP"
                  }
                }
              }
            },
            "503": {
              "description": "数据库暂不可达；连接恢复后返回 UP。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/NotReady"
                  },
                  "example": {
                    "status": "DOWN"
                  }
                }
              }
            }
          }
        }
      },
      "/api/v1/dev/sessions": {
        "post": {
          "operationId": "createDevSession",
          "summary": "用合成住户领取本地会话",
          "tags": [
            "住户会话"
          ],
          "x-stage": "B01",
          "x-owner": "java",
          "security": [],
          "description": "只在 dev/test profile 注册，使用隔离测试库。生产不注册路由。revoked 对应既有已撤权成员，测试还须在发令牌后撤权并复查。",
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/DevSessionInput"
                },
                "example": {
                  "persona": "approved"
                }
              }
            }
          },
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Session"
                  },
                  "example": {
                    "accessToken": "demo-member-token",
                    "tokenType": "Bearer",
                    "expiresAt": "2026-12-03T17:30:00+08:00"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            }
          }
        }
      },
      "/api/v1/auth/wechat": {
        "post": {
          "operationId": "exchangeWechatCode",
          "summary": "微信登录与首次申请凭据",
          "tags": [
            "住户会话"
          ],
          "x-stage": "WX",
          "x-owner": "java",
          "security": [],
          "description": "服务端凭 wx.login 临时 code 换取平台身份。首次登录赋予本人状态与申请权限，复查绑定的小区。",
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/WechatLogin"
                }
              }
            }
          },
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Session"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            },
            "429": {
              "$ref": "#/components/responses/E429"
            },
            "503": {
              "$ref": "#/components/responses/E503"
            }
          }
        }
      },
      "/api/v1/me": {
        "get": {
          "operationId": "getMe",
          "summary": "读取本人身份与当前入区资格",
          "tags": [
            "住户会话"
          ],
          "x-stage": "B01",
          "x-owner": "java",
          "security": [
            {
              "MemberBearer": []
            }
          ],
          "description": "含待审、拒绝与撤权状态。首次申请完成前 memberId 可为 null。回到大厅前据此显示入区状态。",
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Me"
                  },
                  "example": {
                    "memberId": "00000000-0000-4000-8000-000000000101",
                    "communityId": "00000000-0000-4000-8000-000000000001",
                    "nickname": "演示住户",
                    "status": "approved",
                    "allowedActions": [
                      "offers.read",
                      "drafts.create"
                    ]
                  }
                }
              }
            },
            "401": {
              "$ref": "#/components/responses/E401"
            }
          }
        }
      },
      "/api/v1/membership/applications": {
        "post": {
          "operationId": "applyForMembership",
          "summary": "提交或重新申请入区",
          "tags": [
            "住户会话"
          ],
          "x-stage": "WX",
          "x-owner": "java",
          "security": [
            {
              "MemberBearer": []
            }
          ],
          "description": "只受理 new/rejected，服务端从本次凭据解析身份和小区。",
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/Application"
                }
              }
            }
          },
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Me"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            }
          }
        }
      },
      "/api/v1/offers": {
        "get": {
          "operationId": "listOffers",
          "summary": "查本区尚可预订的餐食",
          "tags": [
            "餐食"
          ],
          "x-stage": "B01",
          "x-owner": "java",
          "security": [
            {
              "MemberBearer": []
            }
          ],
          "description": "只返回本区可见餐食帖的已启用报价、正库存与将来截单时间。匿名 401，待审或撤权 403；响应不含餐食。按 serviceDate、cutoffAt、offerId 稳定升序。",
          "parameters": [
            {
              "$ref": "#/components/parameters/ServiceDate"
            },
            {
              "$ref": "#/components/parameters/Slot"
            },
            {
              "$ref": "#/components/parameters/Search"
            },
            {
              "$ref": "#/components/parameters/Cursor"
            },
            {
              "$ref": "#/components/parameters/Limit"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/OfferPage"
                  },
                  "example": {
                    "items": [
                      {
                        "offerId": "00000000-0000-4000-8000-000000000301",
                        "title": "番茄牛腩饭",
                        "unitPriceFen": 1800,
                        "remainingQty": 7,
                        "serviceDate": "2026-12-03",
                        "slots": [
                          "lunch",
                          "dinner"
                        ],
                        "cutoffAt": "2026-12-03T17:00:00+08:00",
                        "termsVersion": 1,
                        "pickupNote": "小区东门公共交接点"
                      }
                    ],
                    "nextCursor": null
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            }
          }
        }
      },
      "/api/v1/offers/{id}": {
        "get": {
          "operationId": "getOffer",
          "summary": "查看当前餐食报价",
          "tags": [
            "餐食"
          ],
          "x-stage": "B02",
          "x-owner": "java",
          "security": [
            {
              "MemberBearer": []
            }
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Offer"
                  },
                  "example": {
                    "offerId": "00000000-0000-4000-8000-000000000301",
                    "title": "番茄牛腩饭",
                    "unitPriceFen": 1800,
                    "remainingQty": 7,
                    "serviceDate": "2026-12-03",
                    "slots": [
                      "lunch",
                      "dinner"
                    ],
                    "cutoffAt": "2026-12-03T17:00:00+08:00",
                    "termsVersion": 1,
                    "pickupNote": "小区东门公共交接点"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            }
          }
        },
        "patch": {
          "operationId": "editOfferTerms",
          "summary": "帖主修改预订条件",
          "tags": [
            "餐食"
          ],
          "x-stage": "B02",
          "x-owner": "java",
          "security": [
            {
              "MemberBearer": []
            }
          ],
          "description": "本人本区供餐帖；按 termsVersion 比较更新，改价后旧草稿需要重新确认。",
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            }
          ],
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/EditTerms"
                }
              }
            }
          },
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Offer"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            }
          }
        }
      },
      "/api/v1/posts": {
        "get": {
          "operationId": "listPosts",
          "summary": "查看本区大厅或本人帖子",
          "tags": [
            "社区"
          ],
          "x-stage": "WX",
          "x-owner": "java",
          "security": [
            {
              "MemberBearer": []
            }
          ],
          "parameters": [
            {
              "name": "category",
              "in": "query",
              "required": false,
              "schema": {
                "type": "string",
                "enum": [
                  "idle",
                  "meal",
                  "sams"
                ]
              }
            },
            {
              "name": "mine",
              "in": "query",
              "required": false,
              "schema": {
                "type": "boolean"
              }
            },
            {
              "$ref": "#/components/parameters/Cursor"
            },
            {
              "$ref": "#/components/parameters/Limit"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/PostPage"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            }
          }
        },
        "post": {
          "operationId": "createPost",
          "summary": "发帖并绑定本人图片",
          "tags": [
            "社区"
          ],
          "x-stage": "WX",
          "x-owner": "java",
          "security": [
            {
              "MemberBearer": []
            }
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/IdempotencyKey"
            }
          ],
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/PostWrite"
                }
              }
            }
          },
          "responses": {
            "201": {
              "description": "已创建资源。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/PostDetail"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            }
          }
        }
      },
      "/api/v1/posts/{id}": {
        "get": {
          "operationId": "getPost",
          "summary": "查看帖子、图片标识及预订入口",
          "tags": [
            "社区"
          ],
          "x-stage": "WX",
          "x-owner": "java",
          "security": [
            {
              "MemberBearer": []
            }
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/PostDetail"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            }
          }
        }
      },
      "/api/v1/posts/{id}/close": {
        "post": {
          "operationId": "closeOwnPost",
          "summary": "帖主关闭帖子",
          "tags": [
            "社区"
          ],
          "x-stage": "WX",
          "x-owner": "java",
          "security": [
            {
              "MemberBearer": []
            }
          ],
          "description": "本区本人操作，停止新预订；既有订单仍可履约。",
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            }
          ],
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/Version"
                }
              }
            }
          },
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Post"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            }
          }
        }
      },
      "/api/v1/posts/{id}/comments": {
        "get": {
          "operationId": "listPostComments",
          "summary": "按可见范围读取帖子留言",
          "tags": [
            "留言"
          ],
          "x-stage": "WX",
          "x-owner": "java",
          "security": [
            {
              "MemberBearer": []
            }
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            },
            {
              "$ref": "#/components/parameters/Cursor"
            },
            {
              "$ref": "#/components/parameters/Limit"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/CommentPage"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            }
          }
        },
        "post": {
          "operationId": "createComment",
          "summary": "发布公开或匿名留言",
          "tags": [
            "留言"
          ],
          "x-stage": "WX",
          "x-owner": "java",
          "security": [
            {
              "MemberBearer": []
            }
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            },
            {
              "$ref": "#/components/parameters/IdempotencyKey"
            }
          ],
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/CommentWrite"
                }
              }
            }
          },
          "responses": {
            "201": {
              "description": "已创建资源。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Comment"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            }
          }
        }
      },
      "/api/v1/comments/{id}": {
        "get": {
          "operationId": "getComment",
          "summary": "按原帖权限查看单条留言上下文",
          "tags": [
            "留言"
          ],
          "x-stage": "WX",
          "x-owner": "java",
          "security": [
            {
              "MemberBearer": []
            }
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/CommentDetail"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            }
          }
        }
      },
      "/api/v1/photos": {
        "post": {
          "operationId": "uploadPrivatePhoto",
          "summary": "上传本区待绑定图片",
          "tags": [
            "私有图片"
          ],
          "x-stage": "WX",
          "x-owner": "java",
          "security": [
            {
              "MemberBearer": []
            }
          ],
          "description": "单张图片单个文件；服务端核验实际 JPEG/PNG/WebP 并生成缩略图，最多 9 张由发帖操作绑定。",
          "parameters": [
            {
              "$ref": "#/components/parameters/IdempotencyKey"
            }
          ],
          "responses": {
            "201": {
              "description": "已创建资源。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Photo"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            },
            "413": {
              "$ref": "#/components/responses/E413"
            },
            "415": {
              "$ref": "#/components/responses/E415"
            }
          },
          "requestBody": {
            "required": true,
            "content": {
              "multipart/form-data": {
                "schema": {
                  "type": "object",
                  "additionalProperties": false,
                  "properties": {
                    "file": {
                      "type": "string",
                      "format": "binary"
                    }
                  },
                  "required": [
                    "file"
                  ]
                }
              }
            }
          }
        }
      },
      "/api/v1/photos/{id}": {
        "get": {
          "operationId": "readPrivatePhoto",
          "summary": "鉴权读取原图或缩略图",
          "tags": [
            "私有图片"
          ],
          "x-stage": "WX",
          "x-owner": "java",
          "security": [
            {
              "MemberBearer": []
            }
          ],
          "description": "已绑定图片每次核对帖可见性，未绑定图片仅本人读取。私有资源使用 Cache-Control: private, no-store。",
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            },
            {
              "name": "variant",
              "in": "query",
              "required": false,
              "schema": {
                "type": "string",
                "enum": [
                  "original",
                  "thumbnail"
                ],
                "default": "thumbnail"
              }
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "image/jpeg": {
                  "schema": {
                    "type": "string",
                    "format": "binary"
                  }
                },
                "image/png": {
                  "schema": {
                    "type": "string",
                    "format": "binary"
                  }
                },
                "image/webp": {
                  "schema": {
                    "type": "string",
                    "format": "binary"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            }
          }
        }
      },
      "/api/v1/order-drafts": {
        "post": {
          "operationId": "createOrderDraft",
          "summary": "按当前价格建手动预订草稿",
          "tags": [
            "预订"
          ],
          "x-stage": "B02",
          "x-owner": "java",
          "security": [
            {
              "MemberBearer": []
            }
          ],
          "description": "source=manual；数量 1 至 5，10 分钟或截单时刻取较早者到期。草稿不占库存；同一买家和键重放相同草稿与原有效期。",
          "parameters": [
            {
              "$ref": "#/components/parameters/IdempotencyKey"
            }
          ],
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/CreateDraft"
                },
                "example": {
                  "offerId": "00000000-0000-4000-8000-000000000301",
                  "slot": "dinner",
                  "qty": 2
                }
              }
            }
          },
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Draft"
                  },
                  "example": {
                    "draftId": "00000000-0000-4000-8000-000000000012",
                    "offerId": "00000000-0000-4000-8000-000000000301",
                    "title": "番茄牛腩饭",
                    "unitPriceFen": 1800,
                    "serviceDate": "2026-12-03",
                    "slot": "dinner",
                    "qty": 2,
                    "totalFen": 3600,
                    "cutoffAt": "2026-12-03T17:00:00+08:00",
                    "expiresAt": "2026-12-03T16:40:00+08:00",
                    "termsVersion": 1,
                    "source": "manual",
                    "pickupNote": "小区东门公共交接点"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            },
            "410": {
              "$ref": "#/components/responses/E410"
            }
          }
        }
      },
      "/api/v1/order-drafts/{id}/confirm": {
        "post": {
          "operationId": "confirmOrderDraft",
          "summary": "买家核价后确认预订",
          "tags": [
            "预订"
          ],
          "x-stage": "B02",
          "x-owner": "java",
          "security": [
            {
              "MemberBearer": []
            }
          ],
          "description": "只接收路径和确认键，Java 在事务内复核资格、开关、库存、版本与截止。仅首次成功扣库存；同一成功请求重放返回同单，草稿全局最多一单。",
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            },
            {
              "$ref": "#/components/parameters/IdempotencyKey"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Order"
                  },
                  "example": {
                    "draftId": "00000000-0000-4000-8000-000000000012",
                    "offerId": "00000000-0000-4000-8000-000000000301",
                    "title": "番茄牛腩饭",
                    "unitPriceFen": 1800,
                    "serviceDate": "2026-12-03",
                    "slot": "dinner",
                    "qty": 2,
                    "totalFen": 3600,
                    "cutoffAt": "2026-12-03T17:00:00+08:00",
                    "termsVersion": 1,
                    "source": "manual",
                    "pickupNote": "小区东门公共交接点",
                    "orderId": "00000000-0000-4000-8000-000000000013",
                    "status": "SUBMITTED",
                    "createdAt": "2026-12-03T16:31:00+08:00",
                    "version": 1
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            },
            "410": {
              "$ref": "#/components/responses/E410"
            }
          }
        }
      },
      "/api/v1/orders": {
        "get": {
          "operationId": "listMyOrders",
          "summary": "查询本人订单或按草稿核对结果",
          "tags": [
            "订单"
          ],
          "x-stage": "B02",
          "x-owner": "java",
          "security": [
            {
              "MemberBearer": []
            }
          ],
          "parameters": [
            {
              "name": "draftId",
              "in": "query",
              "required": false,
              "schema": {
                "type": "string",
                "format": "uuid"
              },
              "description": "仅恢复本人该草稿的提交结果，最多一条；没有匹配订单返回空数组。"
            },
            {
              "name": "status",
              "in": "query",
              "required": false,
              "schema": {
                "type": "string",
                "enum": [
                  "SUBMITTED",
                  "CANCELLED",
                  "COMPLETED"
                ]
              }
            },
            {
              "$ref": "#/components/parameters/Cursor"
            },
            {
              "$ref": "#/components/parameters/Limit"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/OrderPage"
                  },
                  "example": {
                    "items": [
                      {
                        "draftId": "00000000-0000-4000-8000-000000000012",
                        "offerId": "00000000-0000-4000-8000-000000000301",
                        "title": "番茄牛腩饭",
                        "unitPriceFen": 1800,
                        "serviceDate": "2026-12-03",
                        "slot": "dinner",
                        "qty": 2,
                        "totalFen": 3600,
                        "cutoffAt": "2026-12-03T17:00:00+08:00",
                        "termsVersion": 1,
                        "source": "manual",
                        "pickupNote": "小区东门公共交接点",
                        "orderId": "00000000-0000-4000-8000-000000000013",
                        "status": "SUBMITTED",
                        "createdAt": "2026-12-03T16:31:00+08:00",
                        "version": 1
                      }
                    ],
                    "nextCursor": null
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            }
          }
        }
      },
      "/api/v1/orders/{id}": {
        "get": {
          "operationId": "getMyOrder",
          "summary": "查看本人或本人成交餐食的订单详情",
          "tags": [
            "订单"
          ],
          "x-stage": "B02",
          "x-owner": "java",
          "security": [
            {
              "MemberBearer": []
            }
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/OrderDetail"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            }
          }
        }
      },
      "/api/v1/seller/orders": {
        "get": {
          "operationId": "listSellerOrders",
          "summary": "供餐帖主的交接清单",
          "tags": [
            "订单"
          ],
          "x-stage": "B02",
          "x-owner": "java",
          "security": [
            {
              "MemberBearer": []
            }
          ],
          "parameters": [
            {
              "name": "offerId",
              "in": "query",
              "required": false,
              "schema": {
                "type": "string",
                "format": "uuid"
              }
            },
            {
              "name": "status",
              "in": "query",
              "required": false,
              "schema": {
                "type": "string",
                "enum": [
                  "SUBMITTED",
                  "CANCELLED",
                  "COMPLETED"
                ]
              }
            },
            {
              "$ref": "#/components/parameters/Cursor"
            },
            {
              "$ref": "#/components/parameters/Limit"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/OrderPage"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            }
          }
        }
      },
      "/api/v1/orders/{id}/cancel": {
        "post": {
          "operationId": "cancelOrder",
          "summary": "买家取消已提交订单",
          "tags": [
            "订单"
          ],
          "x-stage": "B02",
          "x-owner": "java",
          "security": [
            {
              "MemberBearer": []
            }
          ],
          "description": "仅本单买家可取消，返还一次份数。同键重放返回原结果；互斥终态返回 409 ALREADY_FINAL。",
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            },
            {
              "$ref": "#/components/parameters/IdempotencyKey"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Order"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            }
          }
        }
      },
      "/api/v1/orders/{id}/complete": {
        "post": {
          "operationId": "completeOrder",
          "summary": "供餐帖主完成交接",
          "tags": [
            "订单"
          ],
          "x-stage": "B02",
          "x-owner": "java",
          "security": [
            {
              "MemberBearer": []
            }
          ],
          "description": "仅本单供餐帖主可完成，管理网页使用独立路由。同键重放返回原结果；互斥终态返回 409 ALREADY_FINAL。",
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            },
            {
              "$ref": "#/components/parameters/IdempotencyKey"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Order"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            }
          }
        }
      },
      "/api/v1/chat/messages": {
        "post": {
          "operationId": "sendChatMessage",
          "summary": "向智能客服发送消息",
          "tags": [
            "智能客服"
          ],
          "x-stage": "I01",
          "x-owner": "java",
          "security": [
            {
              "MemberBearer": []
            }
          ],
          "description": "首轮可省 conversationId，由 Java 创建并绑定成员。相同 messageId 重试使用同内容。每人每分钟 10 次；错误后可手动预订。",
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/ChatText"
                },
                "example": {
                  "conversationId": "00000000-0000-4000-8000-000000000020",
                  "messageId": "00000000-0000-4000-8000-000000000021",
                  "text": "今晚还有什么饭？"
                }
              }
            }
          },
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/ChatReply"
                  },
                  "example": {
                    "conversationId": "00000000-0000-4000-8000-000000000020",
                    "messageId": "00000000-0000-4000-8000-000000000021",
                    "kind": "offers",
                    "text": "今晚可预订番茄牛腩饭。",
                    "citations": [],
                    "offers": [
                      {
                        "offerId": "00000000-0000-4000-8000-000000000301",
                        "title": "番茄牛腩饭",
                        "unitPriceFen": 1800,
                        "remainingQty": 7,
                        "serviceDate": "2026-12-03",
                        "slots": [
                          "lunch",
                          "dinner"
                        ],
                        "cutoffAt": "2026-12-03T17:00:00+08:00",
                        "termsVersion": 1,
                        "pickupNote": "小区东门公共交接点"
                      }
                    ]
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            },
            "429": {
              "$ref": "#/components/responses/E429"
            },
            "502": {
              "$ref": "#/components/responses/E502"
            },
            "503": {
              "$ref": "#/components/responses/E503"
            },
            "504": {
              "$ref": "#/components/responses/E504"
            }
          }
        }
      },
      "/api/v1/knowledge/{id}/versions/{revision}": {
        "get": {
          "operationId": "getPublishedRule",
          "summary": "打开住户可见的引用原文",
          "tags": [
            "智能客服"
          ],
          "x-stage": "I01",
          "x-owner": "java",
          "security": [
            {
              "MemberBearer": []
            }
          ],
          "description": "按本区 docId、当前已发布版本读取。撤回或本版本已不可见返回 404。",
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            },
            {
              "name": "revision",
              "in": "path",
              "required": true,
              "schema": {
                "type": "integer",
                "format": "int64",
                "minimum": 1
              }
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/PublishedKnowledge"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            }
          }
        }
      },
      "/api/v1/events/batch": {
        "post": {
          "operationId": "collectClientEvents",
          "summary": "接收去重的客户端浏览事件",
          "tags": [
            "埋点"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "MemberBearer": []
            }
          ],
          "description": "整批校验后提交，重复 eventId 计作 duplicates。服务端校验事件字段白名单并生成 actorKey。",
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/ClientEvents"
                }
              }
            }
          },
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Receipt"
                  },
                  "example": {
                    "accepted": 2,
                    "duplicates": 1
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            },
            "429": {
              "$ref": "#/components/responses/E429"
            }
          }
        }
      },
      "/api/v1/admin/csrf": {
        "get": {
          "operationId": "getAdminCsrf",
          "summary": "获取本会话 CSRF token",
          "tags": [
            "后台会话"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [],
          "description": "同源请求，使用现有 Cookie 或建立预登录会话。登录轮换会话后须再次读取。建议 Cache-Control: no-store。",
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Csrf"
                  }
                }
              },
              "headers": {
                "Set-Cookie": {
                  "schema": {
                    "type": "string"
                  },
                  "description": "未建立会话时写入预登录 cookie；生产 Secure、HttpOnly、SameSite=Lax。"
                }
              }
            }
          }
        }
      },
      "/api/v1/admin/session": {
        "post": {
          "operationId": "loginAdmin",
          "summary": "登录管理台并轮换会话",
          "tags": [
            "后台会话"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "PreAuthCookie": [],
              "CsrfHeader": []
            }
          ],
          "description": "同源浏览器携带预登录 cookie 与对应 CSRF；成功后轮换 Cookie。生产用 HTTPS。",
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/AdminLogin"
                }
              }
            }
          },
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/AdminMe"
                  }
                }
              },
              "headers": {
                "Set-Cookie": {
                  "schema": {
                    "type": "string"
                  },
                  "description": "NB_ADMIN_SESSION=<opaque>; Path=/; HttpOnly; Secure; SameSite=Lax"
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            },
            "429": {
              "$ref": "#/components/responses/E429"
            }
          }
        },
        "get": {
          "operationId": "getAdminSession",
          "summary": "读取当前管理员、角色和有效权限",
          "tags": [
            "后台会话"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": []
            }
          ],
          "x-roles": [
            "super",
            "ops",
            "viewer"
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/AdminMe"
                  }
                }
              }
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            }
          }
        },
        "delete": {
          "operationId": "logoutAdmin",
          "summary": "撤销当前管理会话",
          "tags": [
            "后台会话"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": [],
              "CsrfHeader": []
            }
          ],
          "x-roles": [
            "super",
            "ops",
            "viewer"
          ],
          "responses": {
            "204": {
              "description": "成功，无响应体。"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            }
          }
        }
      },
      "/api/v1/admin/accounts": {
        "get": {
          "operationId": "listAdminAccounts",
          "summary": "查询本区管理员账号",
          "tags": [
            "权限管理"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": []
            }
          ],
          "x-roles": [
            "super"
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/Search"
            },
            {
              "name": "role",
              "in": "query",
              "required": false,
              "schema": {
                "type": "string",
                "enum": [
                  "super",
                  "ops",
                  "viewer"
                ]
              }
            },
            {
              "name": "enabled",
              "in": "query",
              "required": false,
              "schema": {
                "type": "boolean"
              }
            },
            {
              "$ref": "#/components/parameters/Cursor"
            },
            {
              "$ref": "#/components/parameters/Limit"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/AdminAccountPage"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            }
          }
        }
      },
      "/api/v1/admin/accounts/{id}": {
        "patch": {
          "operationId": "changeAdminAccount",
          "summary": "修改其他管理员角色或启停",
          "tags": [
            "权限管理"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": [],
              "CsrfHeader": []
            }
          ],
          "description": "操作成功后变更 authVersion，立即撤销旧会话。保护本人及最后一名有效超管。",
          "x-roles": [
            "super"
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            },
            {
              "$ref": "#/components/parameters/IdempotencyKey"
            }
          ],
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/AccountPatch"
                }
              }
            }
          },
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/AdminAccount"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            }
          }
        }
      },
      "/api/v1/admin/roles": {
        "get": {
          "operationId": "listPresetRoles",
          "summary": "查看预设角色权限矩阵",
          "tags": [
            "权限管理"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": []
            }
          ],
          "x-roles": [
            "super"
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/Cursor"
            },
            {
              "$ref": "#/components/parameters/Limit"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/PresetRolePage"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            }
          }
        }
      },
      "/api/v1/admin/orders": {
        "get": {
          "operationId": "listAdminOrders",
          "summary": "按订单号、日期、菜品和来源查单",
          "tags": [
            "订单管理"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": []
            }
          ],
          "x-roles": [
            "super",
            "ops"
          ],
          "parameters": [
            {
              "name": "orderId",
              "in": "query",
              "required": false,
              "schema": {
                "type": "string",
                "format": "uuid"
              }
            },
            {
              "$ref": "#/components/parameters/Search"
            },
            {
              "name": "status",
              "in": "query",
              "required": false,
              "schema": {
                "type": "string",
                "enum": [
                  "SUBMITTED",
                  "CANCELLED",
                  "COMPLETED"
                ]
              }
            },
            {
              "$ref": "#/components/parameters/Source"
            },
            {
              "$ref": "#/components/parameters/FromDate"
            },
            {
              "$ref": "#/components/parameters/ToDate"
            },
            {
              "$ref": "#/components/parameters/Cursor"
            },
            {
              "$ref": "#/components/parameters/Limit"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/OrderPage"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            }
          }
        }
      },
      "/api/v1/admin/orders/{id}": {
        "get": {
          "operationId": "getAdminOrder",
          "summary": "读取成交快照与履约历史",
          "tags": [
            "订单管理"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": []
            }
          ],
          "x-roles": [
            "super",
            "ops"
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/OrderDetail"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            }
          }
        }
      },
      "/api/v1/admin/orders/{id}/complete": {
        "post": {
          "operationId": "completeAdminOrder",
          "summary": "管理员登记已交接",
          "tags": [
            "订单管理"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": [],
              "CsrfHeader": []
            }
          ],
          "description": "仅 SUBMITTED 可完成。复用买卖双方同一事务和状态检查；同键重放返回原结果，审计一次。",
          "x-roles": [
            "super",
            "ops"
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            },
            {
              "$ref": "#/components/parameters/IdempotencyKey"
            }
          ],
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/Version"
                }
              }
            }
          },
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Order"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            }
          }
        }
      },
      "/api/v1/admin/members": {
        "get": {
          "operationId": "listAdminMembers",
          "summary": "查询住户审核队列",
          "tags": [
            "住户管理"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": []
            }
          ],
          "x-roles": [
            "super",
            "ops"
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/Search"
            },
            {
              "name": "status",
              "in": "query",
              "required": false,
              "schema": {
                "type": "string",
                "enum": [
                  "pending",
                  "approved",
                  "rejected",
                  "revoked"
                ]
              }
            },
            {
              "$ref": "#/components/parameters/Cursor"
            },
            {
              "$ref": "#/components/parameters/Limit"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/MemberPage"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            }
          }
        }
      },
      "/api/v1/admin/members/{id}": {
        "get": {
          "operationId": "getAdminMember",
          "summary": "查看本小区住户申请",
          "tags": [
            "住户管理"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": []
            }
          ],
          "x-roles": [
            "super",
            "ops"
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Member"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            }
          }
        }
      },
      "/api/v1/admin/members/{id}/review": {
        "post": {
          "operationId": "reviewMember",
          "summary": "通过、拒绝申请或撤销资格",
          "tags": [
            "住户管理"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": [],
              "CsrfHeader": []
            }
          ],
          "x-roles": [
            "super",
            "ops"
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            },
            {
              "$ref": "#/components/parameters/IdempotencyKey"
            }
          ],
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/MemberReview"
                },
                "example": {
                  "version": 1,
                  "decision": "reject",
                  "reason": "提交信息不完整"
                }
              }
            }
          },
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Member"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            }
          }
        }
      },
      "/api/v1/admin/posts": {
        "get": {
          "operationId": "listAdminPosts",
          "summary": "按栏目、状态与标题巡查帖子",
          "tags": [
            "帖子管理"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": []
            }
          ],
          "x-roles": [
            "super",
            "ops"
          ],
          "parameters": [
            {
              "name": "category",
              "in": "query",
              "required": false,
              "schema": {
                "type": "string",
                "enum": [
                  "idle",
                  "meal",
                  "sams"
                ]
              }
            },
            {
              "name": "state",
              "in": "query",
              "required": false,
              "schema": {
                "type": "string",
                "enum": [
                  "open",
                  "closed",
                  "hidden"
                ]
              }
            },
            {
              "$ref": "#/components/parameters/Search"
            },
            {
              "$ref": "#/components/parameters/Cursor"
            },
            {
              "$ref": "#/components/parameters/Limit"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/PostPage"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            }
          }
        }
      },
      "/api/v1/admin/posts/{id}": {
        "get": {
          "operationId": "getAdminPost",
          "summary": "查看待处置帖子",
          "tags": [
            "帖子管理"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": []
            }
          ],
          "x-roles": [
            "super",
            "ops"
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/PostDetail"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            }
          }
        }
      },
      "/api/v1/admin/posts/{id}/pin": {
        "post": {
          "operationId": "setPostPinned",
          "summary": "设置或取消栏目置顶",
          "tags": [
            "帖子管理"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": [],
              "CsrfHeader": []
            }
          ],
          "x-roles": [
            "super",
            "ops"
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            },
            {
              "$ref": "#/components/parameters/IdempotencyKey"
            }
          ],
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/Pin"
                }
              }
            }
          },
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Post"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            }
          }
        }
      },
      "/api/v1/admin/posts/{id}/hide": {
        "post": {
          "operationId": "hidePost",
          "summary": "选择处置原因并下架帖子",
          "tags": [
            "帖子管理"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": [],
              "CsrfHeader": []
            }
          ],
          "description": "从大厅移除并阻止基于该帖的新预订。已成交订单继续履约。",
          "x-roles": [
            "super",
            "ops"
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            },
            {
              "$ref": "#/components/parameters/IdempotencyKey"
            }
          ],
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/Moderate"
                }
              }
            }
          },
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Post"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            }
          }
        }
      },
      "/api/v1/admin/comments": {
        "get": {
          "operationId": "listAdminComments",
          "summary": "按原帖、正文与状态巡查留言",
          "tags": [
            "留言管理"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": []
            }
          ],
          "x-roles": [
            "super",
            "ops"
          ],
          "parameters": [
            {
              "name": "postId",
              "in": "query",
              "required": false,
              "schema": {
                "type": "string",
                "format": "uuid"
              }
            },
            {
              "name": "hidden",
              "in": "query",
              "required": false,
              "schema": {
                "type": "boolean"
              }
            },
            {
              "$ref": "#/components/parameters/Search"
            },
            {
              "$ref": "#/components/parameters/Cursor"
            },
            {
              "$ref": "#/components/parameters/Limit"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/CommentPage"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            }
          }
        }
      },
      "/api/v1/admin/comments/{id}": {
        "get": {
          "operationId": "getAdminComment",
          "summary": "查看留言上下文",
          "tags": [
            "留言管理"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": []
            }
          ],
          "description": "匿名真实字段须按原对象明确授权，未授权省略 privateAuthor；跨区或无原可见范围的私密记录返回 404。",
          "x-roles": [
            "super",
            "ops"
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/CommentDetail"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            }
          }
        }
      },
      "/api/v1/admin/comments/{id}/hide": {
        "post": {
          "operationId": "hideComment",
          "summary": "选择原因隐藏留言",
          "tags": [
            "留言管理"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": [],
              "CsrfHeader": []
            }
          ],
          "x-roles": [
            "super",
            "ops"
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            },
            {
              "$ref": "#/components/parameters/IdempotencyKey"
            }
          ],
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/Moderate"
                }
              }
            }
          },
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Comment"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            }
          }
        }
      },
      "/api/v1/admin/feature-flags": {
        "get": {
          "operationId": "listFeatureFlags",
          "summary": "查询预订、客服和留言开关",
          "tags": [
            "功能管理"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": []
            }
          ],
          "x-roles": [
            "super"
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/Cursor"
            },
            {
              "$ref": "#/components/parameters/Limit"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/FeatureFlagPage"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            }
          }
        }
      },
      "/api/v1/admin/feature-flags/{code}": {
        "patch": {
          "operationId": "updateFeatureFlag",
          "summary": "确认影响并切换功能",
          "tags": [
            "功能管理"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": [],
              "CsrfHeader": []
            }
          ],
          "x-roles": [
            "super"
          ],
          "parameters": [
            {
              "name": "code",
              "in": "path",
              "required": true,
              "schema": {
                "type": "string",
                "enum": [
                  "booking",
                  "assistant",
                  "comments"
                ]
              }
            },
            {
              "$ref": "#/components/parameters/IdempotencyKey"
            }
          ],
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/FlagEdit"
                },
                "example": {
                  "enabled": false,
                  "version": 1,
                  "reason": "调整本周供餐安排"
                }
              }
            }
          },
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/FeatureFlag"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            }
          }
        }
      },
      "/api/v1/admin/dictionaries/{type}/items": {
        "get": {
          "operationId": "listDictionaryItems",
          "summary": "维护页面查询所有字典项",
          "tags": [
            "数据字典"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": []
            }
          ],
          "x-roles": [
            "super"
          ],
          "parameters": [
            {
              "name": "type",
              "in": "path",
              "required": true,
              "schema": {
                "type": "string",
                "enum": [
                  "reason",
                  "pickup"
                ]
              }
            },
            {
              "name": "enabled",
              "in": "query",
              "required": false,
              "schema": {
                "type": "boolean"
              }
            },
            {
              "$ref": "#/components/parameters/Search"
            },
            {
              "$ref": "#/components/parameters/Cursor"
            },
            {
              "$ref": "#/components/parameters/Limit"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/DictionaryItemPage"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            }
          }
        },
        "post": {
          "operationId": "createDictionaryItem",
          "summary": "新增业务字典项",
          "tags": [
            "数据字典"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": [],
              "CsrfHeader": []
            }
          ],
          "x-roles": [
            "super"
          ],
          "parameters": [
            {
              "name": "type",
              "in": "path",
              "required": true,
              "schema": {
                "type": "string",
                "enum": [
                  "reason",
                  "pickup"
                ]
              }
            },
            {
              "$ref": "#/components/parameters/IdempotencyKey"
            }
          ],
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/DictCreate"
                },
                "example": {
                  "code": "OFF_TOPIC",
                  "label": "与社区无关",
                  "sortOrder": 10,
                  "enabled": true
                }
              }
            }
          },
          "responses": {
            "201": {
              "description": "已创建资源。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/DictionaryItem"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            }
          }
        }
      },
      "/api/v1/admin/dictionaries/{type}/items/{id}": {
        "patch": {
          "operationId": "updateDictionaryItem",
          "summary": "更新标签、排序及启停",
          "tags": [
            "数据字典"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": [],
              "CsrfHeader": []
            }
          ],
          "x-roles": [
            "super"
          ],
          "parameters": [
            {
              "name": "type",
              "in": "path",
              "required": true,
              "schema": {
                "type": "string",
                "enum": [
                  "reason",
                  "pickup"
                ]
              }
            },
            {
              "$ref": "#/components/parameters/Id"
            },
            {
              "$ref": "#/components/parameters/IdempotencyKey"
            }
          ],
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/DictEdit"
                }
              }
            }
          },
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/DictionaryItem"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            }
          }
        }
      },
      "/api/v1/admin/form-options/{type}": {
        "get": {
          "operationId": "listAdminFormOptions",
          "summary": "获取业务表单可选择的启用字典项",
          "tags": [
            "数据字典"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": []
            }
          ],
          "description": "按当前角色和业务动作授权。处置原因供运营表单选择，停用项不再返回。",
          "x-roles": [
            "super",
            "ops"
          ],
          "parameters": [
            {
              "name": "type",
              "in": "path",
              "required": true,
              "schema": {
                "type": "string",
                "enum": [
                  "reason",
                  "pickup"
                ]
              }
            },
            {
              "$ref": "#/components/parameters/Cursor"
            },
            {
              "$ref": "#/components/parameters/Limit"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/DictionaryItemPage"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            }
          }
        }
      },
      "/api/v1/admin/knowledge": {
        "get": {
          "operationId": "listKnowledge",
          "summary": "查询规则、版本和索引进度",
          "tags": [
            "客服知识"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": []
            }
          ],
          "x-roles": [
            "super",
            "ops"
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/Search"
            },
            {
              "name": "status",
              "in": "query",
              "required": false,
              "schema": {
                "type": "string",
                "enum": [
                  "draft",
                  "published",
                  "withdrawn"
                ]
              }
            },
            {
              "$ref": "#/components/parameters/Cursor"
            },
            {
              "$ref": "#/components/parameters/Limit"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/KnowledgePage"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            }
          }
        },
        "post": {
          "operationId": "createKnowledge",
          "summary": "保存知识草稿",
          "tags": [
            "客服知识"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": [],
              "CsrfHeader": []
            }
          ],
          "x-roles": [
            "super",
            "ops"
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/IdempotencyKey"
            }
          ],
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/KnowledgeWrite"
                }
              }
            }
          },
          "responses": {
            "201": {
              "description": "已创建资源。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Knowledge"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            }
          }
        }
      },
      "/api/v1/admin/knowledge/{id}": {
        "get": {
          "operationId": "getKnowledge",
          "summary": "查看知识草稿、预览和索引状态",
          "tags": [
            "客服知识"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": []
            }
          ],
          "x-roles": [
            "super",
            "ops"
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Knowledge"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            }
          }
        },
        "patch": {
          "operationId": "editKnowledge",
          "summary": "保存新版知识内容",
          "tags": [
            "客服知识"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": [],
              "CsrfHeader": []
            }
          ],
          "x-roles": [
            "super",
            "ops"
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            },
            {
              "$ref": "#/components/parameters/IdempotencyKey"
            }
          ],
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/KnowledgeEdit"
                }
              }
            }
          },
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Knowledge"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            }
          }
        }
      },
      "/api/v1/admin/knowledge/{id}/publish": {
        "post": {
          "operationId": "publishKnowledge",
          "summary": "发布本版本并排队索引",
          "tags": [
            "客服知识"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": [],
              "CsrfHeader": []
            }
          ],
          "description": "索引完成后激活新版本；失败保留上次可用版本。",
          "x-roles": [
            "super",
            "ops"
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            },
            {
              "$ref": "#/components/parameters/IdempotencyKey"
            }
          ],
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/Version"
                }
              }
            }
          },
          "responses": {
            "202": {
              "description": "已接收索引任务。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Knowledge"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            }
          }
        }
      },
      "/api/v1/admin/knowledge/{id}/retry": {
        "post": {
          "operationId": "retryKnowledge",
          "summary": "重试失败的索引任务",
          "tags": [
            "客服知识"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": [],
              "CsrfHeader": []
            }
          ],
          "description": "仅当前失败的待发布版本可重试。",
          "x-roles": [
            "super",
            "ops"
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            },
            {
              "$ref": "#/components/parameters/IdempotencyKey"
            }
          ],
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/Version"
                }
              }
            }
          },
          "responses": {
            "202": {
              "description": "已接收索引任务。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Knowledge"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            }
          }
        }
      },
      "/api/v1/admin/knowledge/{id}/withdraw": {
        "post": {
          "operationId": "withdrawKnowledge",
          "summary": "撤回知识并使旧引用失效",
          "tags": [
            "客服知识"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": [],
              "CsrfHeader": []
            }
          ],
          "description": "本次提交立即移除可见指针并推进撤回版本；旧索引任务不能重新激活。",
          "x-roles": [
            "super",
            "ops"
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            },
            {
              "$ref": "#/components/parameters/IdempotencyKey"
            }
          ],
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/Version"
                }
              }
            }
          },
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Knowledge"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            }
          }
        }
      },
      "/api/v1/admin/metrics": {
        "get": {
          "operationId": "getMetrics",
          "summary": "查看订单、份数、草稿转化和来源分布",
          "tags": [
            "运营看板"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": []
            }
          ],
          "description": "日期须成对传入，默认近 7 个北京时间自然日。订单数与份数按首次提交时间，转化按区间内建草稿及截至 asOf 曾提交的唯一订单，终态仍计。零分母返回 null，待审是实时存量。",
          "x-roles": [
            "super",
            "ops",
            "viewer"
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/FromDate"
            },
            {
              "$ref": "#/components/parameters/ToDate"
            },
            {
              "$ref": "#/components/parameters/Source"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Metrics"
                  },
                  "example": {
                    "from": "2026-12-01",
                    "to": "2026-12-02",
                    "timezone": "Asia/Shanghai",
                    "asOf": "2026-12-02T08:00:00+08:00",
                    "submittedOrders": 1,
                    "submittedQty": 2,
                    "createdDrafts": 2,
                    "convertedDrafts": 1,
                    "draftConversion": 0.5,
                    "pendingMembers": 1,
                    "daily": [
                      {
                        "day": "2026-12-01",
                        "submittedOrders": 1,
                        "submittedQty": 2
                      }
                    ],
                    "sources": [
                      {
                        "source": "manual",
                        "submittedOrders": 1,
                        "share": 1.0
                      },
                      {
                        "source": "agent",
                        "submittedOrders": 0,
                        "share": 0.0
                      }
                    ]
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            }
          }
        }
      },
      "/api/v1/admin/metrics/events": {
        "get": {
          "operationId": "getEventMetrics",
          "summary": "查看 DAU、规则答复有据率和事件计数",
          "tags": [
            "埋点分析"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": []
            }
          ],
          "description": "日期须成对传入，默认近 7 天；零分母返回 null。只含聚合值；规则问答剔除找餐、查单。",
          "x-roles": [
            "super",
            "ops",
            "viewer"
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/FromDate"
            },
            {
              "$ref": "#/components/parameters/ToDate"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/EventMetrics"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            }
          }
        }
      },
      "/api/v1/admin/audit": {
        "get": {
          "operationId": "listAudit",
          "summary": "按操作者、对象、动作和日期查询审计",
          "tags": [
            "操作审计"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "AdminCookie": []
            }
          ],
          "x-roles": [
            "super"
          ],
          "parameters": [
            {
              "name": "actorId",
              "in": "query",
              "required": false,
              "schema": {
                "type": "string",
                "format": "uuid"
              }
            },
            {
              "name": "objectType",
              "in": "query",
              "required": false,
              "schema": {
                "type": "string",
                "minLength": 1,
                "maxLength": 64
              }
            },
            {
              "name": "objectId",
              "in": "query",
              "required": false,
              "schema": {
                "type": "string",
                "minLength": 1,
                "maxLength": 128
              }
            },
            {
              "name": "action",
              "in": "query",
              "required": false,
              "schema": {
                "type": "string",
                "minLength": 1,
                "maxLength": 96
              }
            },
            {
              "$ref": "#/components/parameters/FromDate"
            },
            {
              "$ref": "#/components/parameters/ToDate"
            },
            {
              "$ref": "#/components/parameters/Cursor"
            },
            {
              "$ref": "#/components/parameters/Limit"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/AuditPage"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            }
          }
        }
      },
      "/api/v1/posts/{id}/offer": {
        "post": {
          "operationId": "enableExistingMealOffer",
          "summary": "帖主为既有餐食帖首次设置可预订份数",
          "tags": [
            "餐食"
          ],
          "x-stage": "B02",
          "x-owner": "java",
          "security": [
            {
              "MemberBearer": []
            }
          ],
          "description": "仅本小区可见的本人餐食帖；每帖最多一条报价。库存由午晚餐共享，关闭后可用 PATCH /offers/{id} 重新启用。",
          "parameters": [
            {
              "$ref": "#/components/parameters/Id"
            },
            {
              "$ref": "#/components/parameters/IdempotencyKey"
            }
          ],
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/OfferTerms"
                }
              }
            }
          },
          "responses": {
            "201": {
              "description": "已创建资源。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Offer"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            }
          }
        }
      },
      "/api/v1/form-options/pickup": {
        "get": {
          "operationId": "listResidentPickupOptions",
          "summary": "获取供餐表单可选公共交接点",
          "tags": [
            "餐食"
          ],
          "x-stage": "B03",
          "x-owner": "java",
          "security": [
            {
              "MemberBearer": []
            }
          ],
          "parameters": [
            {
              "$ref": "#/components/parameters/Cursor"
            },
            {
              "$ref": "#/components/parameters/Limit"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/DictionaryItemPage"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            }
          }
        }
      }
    },
    "components": {
      "schemas": {
        "AccountPatch": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "role": {
              "type": "string",
              "enum": [
                "super",
                "ops",
                "viewer"
              ]
            },
            "enabled": {
              "type": "boolean"
            },
            "reason": {
              "type": "string",
              "minLength": 1,
              "maxLength": 240
            },
            "version": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            }
          },
          "required": [
            "version",
            "reason"
          ],
          "description": "role、enabled 至少传一个；服务器锁定本区授权配置后检查最后有效超管与本人。",
          "anyOf": [
            {
              "required": [
                "role"
              ]
            },
            {
              "required": [
                "enabled"
              ]
            }
          ]
        },
        "AdminAccount": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "accountId": {
              "type": "string",
              "format": "uuid"
            },
            "username": {
              "type": "string",
              "minLength": 1,
              "maxLength": 80
            },
            "role": {
              "type": "string",
              "enum": [
                "super",
                "ops",
                "viewer"
              ]
            },
            "enabled": {
              "type": "boolean"
            },
            "version": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            }
          },
          "required": [
            "accountId",
            "username",
            "role",
            "enabled",
            "version"
          ]
        },
        "AdminAccountPage": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "items": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/AdminAccount"
              }
            },
            "nextCursor": {
              "type": "string",
              "minLength": 1,
              "maxLength": 1024,
              "nullable": true
            }
          },
          "required": [
            "items",
            "nextCursor"
          ],
          "description": "末页 nextCursor 为 null。空结果返回空数组。"
        },
        "AdminLogin": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "username": {
              "type": "string",
              "minLength": 1,
              "maxLength": 80
            },
            "password": {
              "type": "string",
              "minLength": 1,
              "maxLength": 256,
              "format": "password",
              "writeOnly": true
            }
          },
          "required": [
            "username",
            "password"
          ]
        },
        "AdminMe": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "accountId": {
              "type": "string",
              "format": "uuid"
            },
            "communityId": {
              "type": "string",
              "format": "uuid"
            },
            "role": {
              "type": "string",
              "enum": [
                "super",
                "ops",
                "viewer"
              ]
            },
            "permissions": {
              "type": "array",
              "items": {
                "type": "string",
                "minLength": 1,
                "maxLength": 80
              }
            }
          },
          "required": [
            "accountId",
            "communityId",
            "role",
            "permissions"
          ]
        },
        "Application": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "nickname": {
              "type": "string",
              "minLength": 1,
              "maxLength": 64
            },
            "building": {
              "type": "string",
              "minLength": 1,
              "maxLength": 40
            },
            "source": {
              "type": "string",
              "enum": [
                "direct",
                "invite"
              ]
            }
          },
          "required": [
            "nickname",
            "source"
          ]
        },
        "Audit": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "auditId": {
              "type": "string",
              "format": "uuid"
            },
            "actorId": {
              "type": "string",
              "format": "uuid"
            },
            "action": {
              "type": "string",
              "minLength": 1,
              "maxLength": 96
            },
            "objectType": {
              "type": "string",
              "minLength": 1,
              "maxLength": 64
            },
            "objectId": {
              "type": "string",
              "minLength": 1,
              "maxLength": 128
            },
            "beforeSummary": {
              "$ref": "#/components/schemas/AuditSummary"
            },
            "afterSummary": {
              "$ref": "#/components/schemas/AuditSummary"
            },
            "reason": {
              "type": "string",
              "minLength": 1,
              "maxLength": 240,
              "nullable": true
            },
            "traceId": {
              "type": "string",
              "minLength": 1,
              "maxLength": 96
            },
            "occurredAt": {
              "type": "string",
              "format": "date-time"
            }
          },
          "required": [
            "auditId",
            "actorId",
            "action",
            "objectType",
            "objectId",
            "beforeSummary",
            "afterSummary",
            "reason",
            "traceId",
            "occurredAt"
          ]
        },
        "AuditPage": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "items": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Audit"
              }
            },
            "nextCursor": {
              "type": "string",
              "minLength": 1,
              "maxLength": 1024,
              "nullable": true
            }
          },
          "required": [
            "items",
            "nextCursor"
          ],
          "description": "末页 nextCursor 为 null。空结果返回空数组。"
        },
        "AuditSummary": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "state": {
              "type": "string",
              "minLength": 1,
              "maxLength": 48
            },
            "enabled": {
              "type": "boolean"
            },
            "role": {
              "type": "string",
              "enum": [
                "super",
                "ops",
                "viewer"
              ]
            },
            "label": {
              "type": "string",
              "minLength": 1,
              "maxLength": 160
            },
            "pinned": {
              "type": "boolean"
            },
            "version": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            },
            "reasonLabel": {
              "type": "string",
              "minLength": 1,
              "maxLength": 160
            },
            "publishedVersion": {
              "type": "integer",
              "format": "int64",
              "minimum": 1,
              "nullable": true
            }
          },
          "description": "经服务端筛选的变更摘要。可为空对象。字段按本次动作选择。"
        },
        "ChatReply": {
          "oneOf": [
            {
              "$ref": "#/components/schemas/ReplySources"
            },
            {
              "$ref": "#/components/schemas/ReplyClarify"
            },
            {
              "$ref": "#/components/schemas/ReplyOffers"
            },
            {
              "$ref": "#/components/schemas/ReplyDraft"
            },
            {
              "$ref": "#/components/schemas/ReplyOrders"
            },
            {
              "$ref": "#/components/schemas/ReplyText"
            },
            {
              "$ref": "#/components/schemas/ReplyFallback"
            }
          ],
          "discriminator": {
            "propertyName": "kind",
            "mapping": {
              "sources": "#/components/schemas/ReplySources",
              "clarify": "#/components/schemas/ReplyClarify",
              "offers": "#/components/schemas/ReplyOffers",
              "draft": "#/components/schemas/ReplyDraft",
              "orders": "#/components/schemas/ReplyOrders",
              "text": "#/components/schemas/ReplyText",
              "fallback": "#/components/schemas/ReplyFallback"
            }
          }
        },
        "ChatText": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "conversationId": {
              "type": "string",
              "format": "uuid"
            },
            "messageId": {
              "type": "string",
              "format": "uuid"
            },
            "text": {
              "type": "string",
              "minLength": 1,
              "maxLength": 2000
            }
          },
          "required": [
            "messageId",
            "text"
          ]
        },
        "Citation": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "docId": {
              "type": "string",
              "format": "uuid"
            },
            "version": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            },
            "section": {
              "type": "string",
              "minLength": 1,
              "maxLength": 160
            },
            "title": {
              "type": "string",
              "minLength": 1,
              "maxLength": 160
            },
            "quote": {
              "type": "string",
              "minLength": 1,
              "maxLength": 1200
            }
          },
          "required": [
            "docId",
            "version",
            "section",
            "title",
            "quote"
          ]
        },
        "ClientEvent": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "eventId": {
              "type": "string",
              "format": "uuid"
            },
            "name": {
              "type": "string",
              "enum": [
                "board_view",
                "post_view",
                "agent_open"
              ]
            },
            "schemaVersion": {
              "type": "integer",
              "enum": [
                1
              ]
            },
            "occurredAt": {
              "type": "string",
              "format": "date-time"
            },
            "postId": {
              "type": "string",
              "format": "uuid"
            }
          },
          "required": [
            "eventId",
            "name",
            "schemaVersion",
            "occurredAt"
          ],
          "description": "post_view 必填 postId，其余事件不传。actorKey、来源、小区、接收时间由 Java 写入。"
        },
        "ClientEvents": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "events": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/ClientEvent"
              },
              "minItems": 1,
              "maxItems": 50
            }
          },
          "required": [
            "events"
          ]
        },
        "Comment": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "commentId": {
              "type": "string",
              "format": "uuid"
            },
            "postId": {
              "type": "string",
              "format": "uuid"
            },
            "body": {
              "type": "string",
              "minLength": 1,
              "maxLength": 400
            },
            "authorLabel": {
              "type": "string",
              "minLength": 1,
              "maxLength": 64
            },
            "visibility": {
              "type": "string",
              "enum": [
                "public",
                "anonymous",
                "legacy_private"
              ]
            },
            "hidden": {
              "type": "boolean"
            },
            "createdAt": {
              "type": "string",
              "format": "date-time"
            },
            "version": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            }
          },
          "required": [
            "commentId",
            "postId",
            "body",
            "authorLabel",
            "visibility",
            "hidden",
            "createdAt",
            "version"
          ],
          "description": "匿名正文使用“匿名住户”署名。legacy_private 整条记录按原可见范围筛选。"
        },
        "CommentDetail": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "commentId": {
              "type": "string",
              "format": "uuid"
            },
            "postId": {
              "type": "string",
              "format": "uuid"
            },
            "body": {
              "type": "string",
              "minLength": 1,
              "maxLength": 400
            },
            "authorLabel": {
              "type": "string",
              "minLength": 1,
              "maxLength": 64
            },
            "visibility": {
              "type": "string",
              "enum": [
                "public",
                "anonymous",
                "legacy_private"
              ]
            },
            "hidden": {
              "type": "boolean"
            },
            "createdAt": {
              "type": "string",
              "format": "date-time"
            },
            "version": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            },
            "privateAuthor": {
              "type": "object",
              "additionalProperties": false,
              "properties": {
                "nickname": {
                  "type": "string",
                  "minLength": 1,
                  "maxLength": 64
                },
                "building": {
                  "type": "string",
                  "minLength": 1,
                  "maxLength": 40,
                  "nullable": true
                },
                "room": {
                  "type": "string",
                  "minLength": 1,
                  "maxLength": 40,
                  "nullable": true
                }
              },
              "required": [
                "nickname",
                "building",
                "room"
              ]
            }
          },
          "required": [
            "commentId",
            "postId",
            "body",
            "authorLabel",
            "visibility",
            "hidden",
            "createdAt",
            "version"
          ],
          "description": "仅本人、帖主或对该内容获明确授权者现场读取 privateAuthor。"
        },
        "CommentPage": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "items": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Comment"
              }
            },
            "nextCursor": {
              "type": "string",
              "minLength": 1,
              "maxLength": 1024,
              "nullable": true
            }
          },
          "required": [
            "items",
            "nextCursor"
          ],
          "description": "末页 nextCursor 为 null。空结果返回空数组。"
        },
        "CommentWrite": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "body": {
              "type": "string",
              "minLength": 1,
              "maxLength": 400
            },
            "visibility": {
              "type": "string",
              "enum": [
                "public",
                "anonymous"
              ]
            },
            "building": {
              "type": "string",
              "minLength": 1,
              "maxLength": 40
            },
            "room": {
              "type": "string",
              "minLength": 1,
              "maxLength": 40
            }
          },
          "required": [
            "body",
            "visibility"
          ]
        },
        "CreateDraft": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "offerId": {
              "type": "string",
              "format": "uuid"
            },
            "slot": {
              "type": "string",
              "enum": [
                "lunch",
                "dinner"
              ]
            },
            "qty": {
              "type": "integer",
              "format": "int32",
              "minimum": 1,
              "maximum": 5
            }
          },
          "required": [
            "offerId",
            "slot",
            "qty"
          ]
        },
        "Csrf": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "token": {
              "type": "string",
              "minLength": 1,
              "maxLength": 4096
            }
          },
          "required": [
            "token"
          ]
        },
        "DevSessionInput": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "persona": {
              "type": "string",
              "enum": [
                "approved",
                "seller",
                "pending",
                "revoked",
                "other"
              ]
            }
          },
          "required": [
            "persona"
          ]
        },
        "DictCreate": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "code": {
              "type": "string",
              "minLength": 1,
              "maxLength": 64,
              "pattern": "^[A-Z][A-Z0-9_]{0,63}$"
            },
            "label": {
              "type": "string",
              "minLength": 1,
              "maxLength": 80
            },
            "sortOrder": {
              "type": "integer",
              "format": "int32",
              "minimum": 0
            },
            "enabled": {
              "type": "boolean"
            }
          },
          "required": [
            "code",
            "label",
            "sortOrder",
            "enabled"
          ]
        },
        "DictEdit": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "label": {
              "type": "string",
              "minLength": 1,
              "maxLength": 80
            },
            "sortOrder": {
              "type": "integer",
              "format": "int32",
              "minimum": 0
            },
            "enabled": {
              "type": "boolean"
            },
            "version": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            }
          },
          "required": [
            "label",
            "sortOrder",
            "enabled",
            "version"
          ]
        },
        "DictionaryItem": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "id": {
              "type": "string",
              "format": "uuid"
            },
            "code": {
              "type": "string",
              "minLength": 1,
              "maxLength": 64,
              "pattern": "^[A-Z][A-Z0-9_]{0,63}$"
            },
            "label": {
              "type": "string",
              "minLength": 1,
              "maxLength": 80
            },
            "sortOrder": {
              "type": "integer",
              "format": "int32",
              "minimum": 0
            },
            "enabled": {
              "type": "boolean"
            },
            "version": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            }
          },
          "required": [
            "id",
            "code",
            "label",
            "sortOrder",
            "enabled",
            "version"
          ]
        },
        "DictionaryItemPage": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "items": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/DictionaryItem"
              }
            },
            "nextCursor": {
              "type": "string",
              "minLength": 1,
              "maxLength": 1024,
              "nullable": true
            }
          },
          "required": [
            "items",
            "nextCursor"
          ],
          "description": "末页 nextCursor 为 null。空结果返回空数组。"
        },
        "Draft": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "draftId": {
              "type": "string",
              "format": "uuid"
            },
            "offerId": {
              "type": "string",
              "format": "uuid"
            },
            "title": {
              "type": "string",
              "minLength": 1,
              "maxLength": 100
            },
            "unitPriceFen": {
              "type": "integer",
              "format": "int32",
              "minimum": 0
            },
            "serviceDate": {
              "type": "string",
              "format": "date"
            },
            "slot": {
              "type": "string",
              "enum": [
                "lunch",
                "dinner"
              ]
            },
            "qty": {
              "type": "integer",
              "format": "int32",
              "minimum": 1,
              "maximum": 5
            },
            "totalFen": {
              "type": "integer",
              "format": "int64",
              "minimum": 0
            },
            "cutoffAt": {
              "type": "string",
              "format": "date-time"
            },
            "termsVersion": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            },
            "source": {
              "type": "string",
              "enum": [
                "manual",
                "agent"
              ]
            },
            "pickupNote": {
              "type": "string",
              "minLength": 1,
              "maxLength": 240
            },
            "expiresAt": {
              "type": "string",
              "format": "date-time"
            }
          },
          "required": [
            "draftId",
            "offerId",
            "title",
            "unitPriceFen",
            "serviceDate",
            "slot",
            "qty",
            "totalFen",
            "cutoffAt",
            "termsVersion",
            "source",
            "pickupNote",
            "expiresAt"
          ]
        },
        "EditTerms": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "termsVersion": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            },
            "enabled": {
              "type": "boolean"
            },
            "serviceDate": {
              "type": "string",
              "format": "date"
            },
            "slots": {
              "type": "array",
              "items": {
                "type": "string",
                "enum": [
                  "lunch",
                  "dinner"
                ]
              },
              "minItems": 1,
              "maxItems": 2,
              "uniqueItems": true
            },
            "cutoffAt": {
              "type": "string",
              "format": "date-time"
            },
            "unitPriceFen": {
              "type": "integer",
              "format": "int32",
              "minimum": 0
            },
            "pickupNote": {
              "type": "string",
              "minLength": 1,
              "maxLength": 240
            }
          },
          "required": [
            "termsVersion",
            "enabled",
            "serviceDate",
            "slots",
            "cutoffAt",
            "unitPriceFen",
            "pickupNote"
          ],
          "description": "条件更新不覆盖当前库存。供餐日、餐别、价格、交接说明或截止变化递增 termsVersion。"
        },
        "Error": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "code": {
              "type": "string",
              "minLength": 1,
              "maxLength": 64,
              "example": "MEMBER_REVOKED"
            },
            "message": {
              "type": "string",
              "minLength": 1,
              "maxLength": 300,
              "example": "当前成员资格已撤销"
            },
            "traceId": {
              "type": "string",
              "minLength": 1,
              "maxLength": 96,
              "example": "demo-trace-001"
            }
          },
          "required": [
            "code",
            "message",
            "traceId"
          ]
        },
        "EventMetrics": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "from": {
              "type": "string",
              "format": "date"
            },
            "to": {
              "type": "string",
              "format": "date"
            },
            "timezone": {
              "type": "string",
              "enum": [
                "Asia/Shanghai"
              ]
            },
            "asOf": {
              "type": "string",
              "format": "date-time"
            },
            "daily": {
              "type": "array",
              "items": {
                "type": "object",
                "additionalProperties": false,
                "properties": {
                  "day": {
                    "type": "string",
                    "format": "date"
                  },
                  "activeMembers": {
                    "type": "integer",
                    "format": "int32",
                    "minimum": 0
                  },
                  "ruleAnswers": {
                    "type": "integer",
                    "format": "int32",
                    "minimum": 0
                  },
                  "citedRuleAnswers": {
                    "type": "integer",
                    "format": "int32",
                    "minimum": 0
                  },
                  "citationRate": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 1,
                    "nullable": true
                  }
                },
                "required": [
                  "day",
                  "activeMembers",
                  "ruleAnswers",
                  "citedRuleAnswers",
                  "citationRate"
                ]
              }
            },
            "counts": {
              "type": "array",
              "items": {
                "type": "object",
                "additionalProperties": false,
                "properties": {
                  "name": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 80
                  },
                  "count": {
                    "type": "integer",
                    "format": "int32",
                    "minimum": 0
                  }
                },
                "required": [
                  "name",
                  "count"
                ]
              }
            }
          },
          "required": [
            "from",
            "to",
            "timezone",
            "asOf",
            "daily",
            "counts"
          ]
        },
        "FeatureFlag": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "code": {
              "type": "string",
              "enum": [
                "booking",
                "assistant",
                "comments"
              ]
            },
            "enabled": {
              "type": "boolean"
            },
            "impact": {
              "type": "string",
              "minLength": 1,
              "maxLength": 300
            },
            "version": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            }
          },
          "required": [
            "code",
            "enabled",
            "impact",
            "version"
          ]
        },
        "FeatureFlagPage": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "items": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/FeatureFlag"
              }
            },
            "nextCursor": {
              "type": "string",
              "minLength": 1,
              "maxLength": 1024,
              "nullable": true
            }
          },
          "required": [
            "items",
            "nextCursor"
          ],
          "description": "末页 nextCursor 为 null。空结果返回空数组。"
        },
        "FlagEdit": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "enabled": {
              "type": "boolean"
            },
            "reason": {
              "type": "string",
              "minLength": 1,
              "maxLength": 240
            },
            "version": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            }
          },
          "required": [
            "enabled",
            "reason",
            "version"
          ]
        },
        "Knowledge": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "docId": {
              "type": "string",
              "format": "uuid"
            },
            "version": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            },
            "title": {
              "type": "string",
              "minLength": 1,
              "maxLength": 160
            },
            "sections": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/KnowledgeSection"
              }
            },
            "status": {
              "type": "string",
              "enum": [
                "draft",
                "published",
                "withdrawn"
              ]
            },
            "publishedVersion": {
              "type": "integer",
              "format": "int64",
              "minimum": 1,
              "nullable": true
            },
            "indexStatus": {
              "type": "string",
              "enum": [
                "draft",
                "queued",
                "indexing",
                "ready",
                "failed"
              ]
            },
            "updatedAt": {
              "type": "string",
              "format": "date-time"
            }
          },
          "required": [
            "docId",
            "version",
            "title",
            "sections",
            "status",
            "publishedVersion",
            "indexStatus",
            "updatedAt"
          ]
        },
        "KnowledgeEdit": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "title": {
              "type": "string",
              "minLength": 1,
              "maxLength": 160
            },
            "sections": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/KnowledgeSection"
              },
              "minItems": 1,
              "maxItems": 100
            },
            "version": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            }
          },
          "required": [
            "title",
            "sections",
            "version"
          ]
        },
        "KnowledgePage": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "items": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Knowledge"
              }
            },
            "nextCursor": {
              "type": "string",
              "minLength": 1,
              "maxLength": 1024,
              "nullable": true
            }
          },
          "required": [
            "items",
            "nextCursor"
          ],
          "description": "末页 nextCursor 为 null。空结果返回空数组。"
        },
        "KnowledgeSection": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "section": {
              "type": "string",
              "minLength": 1,
              "maxLength": 160
            },
            "text": {
              "type": "string",
              "minLength": 1,
              "maxLength": 6000
            }
          },
          "required": [
            "section",
            "text"
          ]
        },
        "KnowledgeWrite": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "title": {
              "type": "string",
              "minLength": 1,
              "maxLength": 160
            },
            "sections": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/KnowledgeSection"
              },
              "minItems": 1,
              "maxItems": 100
            }
          },
          "required": [
            "title",
            "sections"
          ]
        },
        "Me": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "memberId": {
              "type": "string",
              "format": "uuid",
              "nullable": true
            },
            "communityId": {
              "type": "string",
              "format": "uuid"
            },
            "status": {
              "type": "string",
              "enum": [
                "new",
                "pending",
                "approved",
                "rejected",
                "revoked"
              ]
            },
            "nickname": {
              "type": "string",
              "minLength": 1,
              "maxLength": 64,
              "nullable": true
            },
            "allowedActions": {
              "type": "array",
              "items": {
                "type": "string",
                "minLength": 1,
                "maxLength": 64
              }
            }
          },
          "required": [
            "memberId",
            "communityId",
            "status",
            "nickname",
            "allowedActions"
          ]
        },
        "Member": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "memberId": {
              "type": "string",
              "format": "uuid"
            },
            "nickname": {
              "type": "string",
              "minLength": 1,
              "maxLength": 64
            },
            "building": {
              "type": "string",
              "minLength": 1,
              "maxLength": 40,
              "nullable": true
            },
            "status": {
              "type": "string",
              "enum": [
                "pending",
                "approved",
                "rejected",
                "revoked"
              ]
            },
            "source": {
              "type": "string",
              "enum": [
                "direct",
                "invite"
              ]
            },
            "createdAt": {
              "type": "string",
              "format": "date-time"
            },
            "version": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            }
          },
          "required": [
            "memberId",
            "nickname",
            "building",
            "status",
            "source",
            "createdAt",
            "version"
          ]
        },
        "MemberPage": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "items": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Member"
              }
            },
            "nextCursor": {
              "type": "string",
              "minLength": 1,
              "maxLength": 1024,
              "nullable": true
            }
          },
          "required": [
            "items",
            "nextCursor"
          ],
          "description": "末页 nextCursor 为 null。空结果返回空数组。"
        },
        "MemberReview": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "decision": {
              "type": "string",
              "enum": [
                "approve",
                "reject",
                "revoke"
              ]
            },
            "reason": {
              "type": "string",
              "minLength": 1,
              "maxLength": 240
            },
            "version": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            }
          },
          "required": [
            "version",
            "decision"
          ],
          "description": "拒绝及撤权必须填写原因。"
        },
        "Metrics": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "from": {
              "type": "string",
              "format": "date"
            },
            "to": {
              "type": "string",
              "format": "date"
            },
            "timezone": {
              "type": "string",
              "enum": [
                "Asia/Shanghai"
              ]
            },
            "asOf": {
              "type": "string",
              "format": "date-time"
            },
            "submittedOrders": {
              "type": "integer",
              "format": "int32",
              "minimum": 0
            },
            "submittedQty": {
              "type": "integer",
              "format": "int32",
              "minimum": 0
            },
            "createdDrafts": {
              "type": "integer",
              "format": "int32",
              "minimum": 0
            },
            "convertedDrafts": {
              "type": "integer",
              "format": "int32",
              "minimum": 0
            },
            "draftConversion": {
              "type": "number",
              "minimum": 0,
              "maximum": 1,
              "nullable": true
            },
            "pendingMembers": {
              "type": "integer",
              "format": "int32",
              "minimum": 0
            },
            "daily": {
              "type": "array",
              "items": {
                "type": "object",
                "additionalProperties": false,
                "properties": {
                  "day": {
                    "type": "string",
                    "format": "date"
                  },
                  "submittedOrders": {
                    "type": "integer",
                    "format": "int32",
                    "minimum": 0
                  },
                  "submittedQty": {
                    "type": "integer",
                    "format": "int32",
                    "minimum": 0
                  }
                },
                "required": [
                  "day",
                  "submittedOrders",
                  "submittedQty"
                ]
              }
            },
            "sources": {
              "type": "array",
              "items": {
                "type": "object",
                "additionalProperties": false,
                "properties": {
                  "source": {
                    "type": "string",
                    "enum": [
                      "manual",
                      "agent"
                    ]
                  },
                  "submittedOrders": {
                    "type": "integer",
                    "format": "int32",
                    "minimum": 0
                  },
                  "share": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 1,
                    "nullable": true
                  }
                },
                "required": [
                  "source",
                  "submittedOrders",
                  "share"
                ]
              }
            }
          },
          "required": [
            "from",
            "to",
            "timezone",
            "asOf",
            "submittedOrders",
            "submittedQty",
            "createdDrafts",
            "convertedDrafts",
            "draftConversion",
            "pendingMembers",
            "daily",
            "sources"
          ]
        },
        "Moderate": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "reasonCode": {
              "type": "string",
              "minLength": 1,
              "maxLength": 64
            },
            "reasonNote": {
              "type": "string",
              "minLength": 1,
              "maxLength": 240
            },
            "version": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            }
          },
          "required": [
            "version",
            "reasonCode"
          ],
          "description": "使用启用的处置原因码；审计保存当时标签与备注。"
        },
        "NotReady": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "status": {
              "type": "string",
              "enum": [
                "DOWN",
                "OUT_OF_SERVICE"
              ]
            }
          },
          "required": [
            "status"
          ]
        },
        "Offer": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "offerId": {
              "type": "string",
              "format": "uuid"
            },
            "title": {
              "type": "string",
              "minLength": 1,
              "maxLength": 100
            },
            "unitPriceFen": {
              "type": "integer",
              "format": "int32",
              "minimum": 0
            },
            "remainingQty": {
              "type": "integer",
              "format": "int32",
              "minimum": 0
            },
            "serviceDate": {
              "type": "string",
              "format": "date"
            },
            "slots": {
              "type": "array",
              "items": {
                "type": "string",
                "enum": [
                  "lunch",
                  "dinner"
                ]
              },
              "minItems": 1,
              "maxItems": 2,
              "uniqueItems": true
            },
            "cutoffAt": {
              "type": "string",
              "format": "date-time"
            },
            "termsVersion": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            },
            "pickupNote": {
              "type": "string",
              "minLength": 1,
              "maxLength": 240
            }
          },
          "required": [
            "offerId",
            "title",
            "unitPriceFen",
            "remainingQty",
            "serviceDate",
            "slots",
            "cutoffAt",
            "termsVersion",
            "pickupNote"
          ]
        },
        "OfferPage": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "items": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Offer"
              }
            },
            "nextCursor": {
              "type": "string",
              "minLength": 1,
              "maxLength": 1024,
              "nullable": true
            }
          },
          "required": [
            "items",
            "nextCursor"
          ],
          "description": "末页 nextCursor 为 null。空结果返回空数组。"
        },
        "OfferTerms": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "enabled": {
              "type": "boolean"
            },
            "serviceDate": {
              "type": "string",
              "format": "date"
            },
            "slots": {
              "type": "array",
              "items": {
                "type": "string",
                "enum": [
                  "lunch",
                  "dinner"
                ]
              },
              "minItems": 1,
              "maxItems": 2,
              "uniqueItems": true
            },
            "cutoffAt": {
              "type": "string",
              "format": "date-time"
            },
            "unitPriceFen": {
              "type": "integer",
              "format": "int32",
              "minimum": 0
            },
            "remainingQty": {
              "type": "integer",
              "format": "int32",
              "minimum": 0
            },
            "pickupNote": {
              "type": "string",
              "minLength": 1,
              "maxLength": 240
            }
          },
          "required": [
            "enabled",
            "serviceDate",
            "slots",
            "cutoffAt",
            "unitPriceFen",
            "remainingQty",
            "pickupNote"
          ]
        },
        "Order": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "draftId": {
              "type": "string",
              "format": "uuid"
            },
            "offerId": {
              "type": "string",
              "format": "uuid"
            },
            "title": {
              "type": "string",
              "minLength": 1,
              "maxLength": 100
            },
            "unitPriceFen": {
              "type": "integer",
              "format": "int32",
              "minimum": 0
            },
            "serviceDate": {
              "type": "string",
              "format": "date"
            },
            "slot": {
              "type": "string",
              "enum": [
                "lunch",
                "dinner"
              ]
            },
            "qty": {
              "type": "integer",
              "format": "int32",
              "minimum": 1,
              "maximum": 5
            },
            "totalFen": {
              "type": "integer",
              "format": "int64",
              "minimum": 0
            },
            "cutoffAt": {
              "type": "string",
              "format": "date-time"
            },
            "termsVersion": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            },
            "source": {
              "type": "string",
              "enum": [
                "manual",
                "agent"
              ]
            },
            "pickupNote": {
              "type": "string",
              "minLength": 1,
              "maxLength": 240
            },
            "orderId": {
              "type": "string",
              "format": "uuid"
            },
            "status": {
              "type": "string",
              "enum": [
                "SUBMITTED",
                "CANCELLED",
                "COMPLETED"
              ]
            },
            "createdAt": {
              "type": "string",
              "format": "date-time"
            },
            "version": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            }
          },
          "required": [
            "draftId",
            "offerId",
            "title",
            "unitPriceFen",
            "serviceDate",
            "slot",
            "qty",
            "totalFen",
            "cutoffAt",
            "termsVersion",
            "source",
            "pickupNote",
            "orderId",
            "status",
            "createdAt",
            "version"
          ]
        },
        "OrderDetail": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "draftId": {
              "type": "string",
              "format": "uuid"
            },
            "offerId": {
              "type": "string",
              "format": "uuid"
            },
            "title": {
              "type": "string",
              "minLength": 1,
              "maxLength": 100
            },
            "unitPriceFen": {
              "type": "integer",
              "format": "int32",
              "minimum": 0
            },
            "serviceDate": {
              "type": "string",
              "format": "date"
            },
            "slot": {
              "type": "string",
              "enum": [
                "lunch",
                "dinner"
              ]
            },
            "qty": {
              "type": "integer",
              "format": "int32",
              "minimum": 1,
              "maximum": 5
            },
            "totalFen": {
              "type": "integer",
              "format": "int64",
              "minimum": 0
            },
            "cutoffAt": {
              "type": "string",
              "format": "date-time"
            },
            "termsVersion": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            },
            "source": {
              "type": "string",
              "enum": [
                "manual",
                "agent"
              ]
            },
            "pickupNote": {
              "type": "string",
              "minLength": 1,
              "maxLength": 240
            },
            "orderId": {
              "type": "string",
              "format": "uuid"
            },
            "status": {
              "type": "string",
              "enum": [
                "SUBMITTED",
                "CANCELLED",
                "COMPLETED"
              ]
            },
            "createdAt": {
              "type": "string",
              "format": "date-time"
            },
            "version": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            },
            "history": {
              "type": "array",
              "items": {
                "type": "object",
                "additionalProperties": false,
                "properties": {
                  "status": {
                    "type": "string",
                    "enum": [
                      "SUBMITTED",
                      "CANCELLED",
                      "COMPLETED"
                    ]
                  },
                  "at": {
                    "type": "string",
                    "format": "date-time"
                  },
                  "actorKind": {
                    "type": "string",
                    "enum": [
                      "buyer",
                      "seller",
                      "admin"
                    ]
                  }
                },
                "required": [
                  "status",
                  "at",
                  "actorKind"
                ]
              }
            }
          },
          "required": [
            "draftId",
            "offerId",
            "title",
            "unitPriceFen",
            "serviceDate",
            "slot",
            "qty",
            "totalFen",
            "cutoffAt",
            "termsVersion",
            "source",
            "pickupNote",
            "orderId",
            "status",
            "createdAt",
            "version",
            "history"
          ]
        },
        "OrderPage": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "items": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Order"
              }
            },
            "nextCursor": {
              "type": "string",
              "minLength": 1,
              "maxLength": 1024,
              "nullable": true
            }
          },
          "required": [
            "items",
            "nextCursor"
          ],
          "description": "末页 nextCursor 为 null。空结果返回空数组。"
        },
        "Photo": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "photoId": {
              "type": "string",
              "format": "uuid"
            }
          },
          "required": [
            "photoId"
          ],
          "description": "对象标识。原图和缩略图均通过鉴权下载入口读取。"
        },
        "Pin": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "pinned": {
              "type": "boolean"
            },
            "version": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            }
          },
          "required": [
            "pinned",
            "version"
          ]
        },
        "Post": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "postId": {
              "type": "string",
              "format": "uuid"
            },
            "title": {
              "type": "string",
              "minLength": 1,
              "maxLength": 100
            },
            "body": {
              "type": "string",
              "minLength": 1,
              "maxLength": 1200
            },
            "category": {
              "type": "string",
              "enum": [
                "idle",
                "meal",
                "sams"
              ]
            },
            "state": {
              "type": "string",
              "enum": [
                "open",
                "closed",
                "hidden"
              ]
            },
            "displayPriceFen": {
              "type": "integer",
              "format": "int32",
              "minimum": 0,
              "nullable": true
            },
            "serviceDate": {
              "type": "string",
              "format": "date",
              "nullable": true
            },
            "slots": {
              "type": "array",
              "items": {
                "type": "string",
                "enum": [
                  "lunch",
                  "dinner"
                ]
              },
              "maxItems": 2,
              "uniqueItems": true
            },
            "cutoffAt": {
              "type": "string",
              "format": "date-time",
              "nullable": true
            },
            "photos": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Photo"
              },
              "maxItems": 9
            },
            "pinned": {
              "type": "boolean"
            },
            "createdAt": {
              "type": "string",
              "format": "date-time"
            },
            "version": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            }
          },
          "required": [
            "postId",
            "title",
            "body",
            "category",
            "state",
            "displayPriceFen",
            "serviceDate",
            "slots",
            "cutoffAt",
            "photos",
            "pinned",
            "createdAt",
            "version"
          ]
        },
        "PostDetail": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "postId": {
              "type": "string",
              "format": "uuid"
            },
            "title": {
              "type": "string",
              "minLength": 1,
              "maxLength": 100
            },
            "body": {
              "type": "string",
              "minLength": 1,
              "maxLength": 1200
            },
            "category": {
              "type": "string",
              "enum": [
                "idle",
                "meal",
                "sams"
              ]
            },
            "state": {
              "type": "string",
              "enum": [
                "open",
                "closed",
                "hidden"
              ]
            },
            "displayPriceFen": {
              "type": "integer",
              "format": "int32",
              "minimum": 0,
              "nullable": true
            },
            "serviceDate": {
              "type": "string",
              "format": "date",
              "nullable": true
            },
            "slots": {
              "type": "array",
              "items": {
                "type": "string",
                "enum": [
                  "lunch",
                  "dinner"
                ]
              },
              "maxItems": 2,
              "uniqueItems": true
            },
            "cutoffAt": {
              "type": "string",
              "format": "date-time",
              "nullable": true
            },
            "photos": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Photo"
              },
              "maxItems": 9
            },
            "pinned": {
              "type": "boolean"
            },
            "createdAt": {
              "type": "string",
              "format": "date-time"
            },
            "version": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            },
            "offer": {
              "$ref": "#/components/schemas/Offer"
            },
            "authorLabel": {
              "type": "string",
              "minLength": 1,
              "maxLength": 64
            },
            "mine": {
              "type": "boolean"
            }
          },
          "required": [
            "postId",
            "title",
            "body",
            "category",
            "state",
            "displayPriceFen",
            "serviceDate",
            "slots",
            "cutoffAt",
            "photos",
            "pinned",
            "createdAt",
            "version",
            "authorLabel",
            "mine"
          ],
          "description": "有预订记录时返回 offer。"
        },
        "PostPage": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "items": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Post"
              }
            },
            "nextCursor": {
              "type": "string",
              "minLength": 1,
              "maxLength": 1024,
              "nullable": true
            }
          },
          "required": [
            "items",
            "nextCursor"
          ],
          "description": "末页 nextCursor 为 null。空结果返回空数组。"
        },
        "PostWrite": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "category": {
              "type": "string",
              "enum": [
                "idle",
                "meal",
                "sams"
              ]
            },
            "title": {
              "type": "string",
              "minLength": 1,
              "maxLength": 100
            },
            "body": {
              "type": "string",
              "minLength": 1,
              "maxLength": 1200
            },
            "displayPriceFen": {
              "type": "integer",
              "format": "int32",
              "minimum": 0,
              "nullable": true
            },
            "serviceDate": {
              "type": "string",
              "format": "date"
            },
            "slots": {
              "type": "array",
              "items": {
                "type": "string",
                "enum": [
                  "lunch",
                  "dinner"
                ]
              },
              "minItems": 1,
              "maxItems": 2,
              "uniqueItems": true
            },
            "cutoffAt": {
              "type": "string",
              "format": "date-time"
            },
            "photoIds": {
              "type": "array",
              "items": {
                "type": "string",
                "format": "uuid"
              },
              "maxItems": 9,
              "uniqueItems": true
            },
            "offer": {
              "$ref": "#/components/schemas/OfferTerms"
            },
            "reminderEnabled": {
              "type": "boolean"
            }
          },
          "required": [
            "category",
            "title",
            "body"
          ],
          "description": "餐食必传 serviceDate/slots/cutoffAt，拼单必传 cutoffAt。仅餐食可附 offer；服务端核对两组日期、餐别与截止相同。photoIds 须为本人本区待绑定图片。"
        },
        "PresetRole": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "role": {
              "type": "string",
              "enum": [
                "super",
                "ops",
                "viewer"
              ]
            },
            "label": {
              "type": "string",
              "minLength": 1,
              "maxLength": 64
            },
            "permissions": {
              "type": "array",
              "items": {
                "type": "string",
                "minLength": 1,
                "maxLength": 80
              }
            }
          },
          "required": [
            "role",
            "label",
            "permissions"
          ]
        },
        "PresetRolePage": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "items": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/PresetRole"
              }
            },
            "nextCursor": {
              "type": "string",
              "minLength": 1,
              "maxLength": 1024,
              "nullable": true
            }
          },
          "required": [
            "items",
            "nextCursor"
          ],
          "description": "末页 nextCursor 为 null。空结果返回空数组。"
        },
        "PublishedKnowledge": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "docId": {
              "type": "string",
              "format": "uuid"
            },
            "version": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            },
            "title": {
              "type": "string",
              "minLength": 1,
              "maxLength": 160
            },
            "sections": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/KnowledgeSection"
              }
            }
          },
          "required": [
            "docId",
            "version",
            "title",
            "sections"
          ]
        },
        "Ready": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "status": {
              "type": "string",
              "enum": [
                "UP"
              ]
            }
          },
          "required": [
            "status"
          ]
        },
        "Receipt": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "accepted": {
              "type": "integer",
              "format": "int32",
              "minimum": 0
            },
            "duplicates": {
              "type": "integer",
              "format": "int32",
              "minimum": 0
            }
          },
          "required": [
            "accepted",
            "duplicates"
          ]
        },
        "ReplyClarify": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "conversationId": {
              "type": "string",
              "format": "uuid"
            },
            "messageId": {
              "type": "string",
              "format": "uuid"
            },
            "kind": {
              "type": "string",
              "enum": [
                "clarify"
              ]
            },
            "text": {
              "type": "string",
              "minLength": 1,
              "maxLength": 4000
            },
            "citations": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Citation"
              }
            },
            "offers": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Offer"
              }
            }
          },
          "required": [
            "conversationId",
            "messageId",
            "kind",
            "text",
            "citations"
          ]
        },
        "ReplyDraft": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "conversationId": {
              "type": "string",
              "format": "uuid"
            },
            "messageId": {
              "type": "string",
              "format": "uuid"
            },
            "kind": {
              "type": "string",
              "enum": [
                "draft"
              ]
            },
            "text": {
              "type": "string",
              "minLength": 1,
              "maxLength": 4000
            },
            "citations": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Citation"
              }
            },
            "draft": {
              "$ref": "#/components/schemas/Draft"
            }
          },
          "required": [
            "conversationId",
            "messageId",
            "kind",
            "text",
            "citations",
            "draft"
          ]
        },
        "ReplyFallback": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "conversationId": {
              "type": "string",
              "format": "uuid"
            },
            "messageId": {
              "type": "string",
              "format": "uuid"
            },
            "kind": {
              "type": "string",
              "enum": [
                "fallback"
              ]
            },
            "text": {
              "type": "string",
              "minLength": 1,
              "maxLength": 4000
            },
            "citations": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Citation"
              }
            },
            "actions": {
              "type": "array",
              "items": {
                "type": "string",
                "enum": [
                  "rules",
                  "offers",
                  "my_orders",
                  "contact_admin"
                ]
              },
              "minItems": 1
            }
          },
          "required": [
            "conversationId",
            "messageId",
            "kind",
            "text",
            "citations",
            "actions"
          ]
        },
        "ReplyOffers": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "conversationId": {
              "type": "string",
              "format": "uuid"
            },
            "messageId": {
              "type": "string",
              "format": "uuid"
            },
            "kind": {
              "type": "string",
              "enum": [
                "offers"
              ]
            },
            "text": {
              "type": "string",
              "minLength": 1,
              "maxLength": 4000
            },
            "citations": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Citation"
              }
            },
            "offers": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Offer"
              }
            }
          },
          "required": [
            "conversationId",
            "messageId",
            "kind",
            "text",
            "citations",
            "offers"
          ]
        },
        "ReplyOrders": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "conversationId": {
              "type": "string",
              "format": "uuid"
            },
            "messageId": {
              "type": "string",
              "format": "uuid"
            },
            "kind": {
              "type": "string",
              "enum": [
                "orders"
              ]
            },
            "text": {
              "type": "string",
              "minLength": 1,
              "maxLength": 4000
            },
            "citations": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Citation"
              }
            },
            "orders": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Order"
              }
            }
          },
          "required": [
            "conversationId",
            "messageId",
            "kind",
            "text",
            "citations",
            "orders"
          ]
        },
        "ReplySources": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "conversationId": {
              "type": "string",
              "format": "uuid"
            },
            "messageId": {
              "type": "string",
              "format": "uuid"
            },
            "kind": {
              "type": "string",
              "enum": [
                "sources"
              ]
            },
            "text": {
              "type": "string",
              "minLength": 1,
              "maxLength": 4000
            },
            "citations": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Citation"
              },
              "minItems": 1
            }
          },
          "required": [
            "conversationId",
            "messageId",
            "kind",
            "text",
            "citations"
          ]
        },
        "ReplyText": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "conversationId": {
              "type": "string",
              "format": "uuid"
            },
            "messageId": {
              "type": "string",
              "format": "uuid"
            },
            "kind": {
              "type": "string",
              "enum": [
                "text"
              ]
            },
            "text": {
              "type": "string",
              "minLength": 1,
              "maxLength": 4000
            },
            "citations": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Citation"
              }
            }
          },
          "required": [
            "conversationId",
            "messageId",
            "kind",
            "text",
            "citations"
          ]
        },
        "Session": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "accessToken": {
              "type": "string",
              "minLength": 1,
              "maxLength": 4096
            },
            "tokenType": {
              "type": "string",
              "enum": [
                "Bearer"
              ]
            },
            "expiresAt": {
              "type": "string",
              "format": "date-time"
            }
          },
          "required": [
            "accessToken",
            "tokenType",
            "expiresAt"
          ]
        },
        "Version": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "version": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            }
          },
          "required": [
            "version"
          ]
        },
        "WechatLogin": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "code": {
              "type": "string",
              "minLength": 1,
              "maxLength": 256
            },
            "communityCode": {
              "type": "string",
              "minLength": 1,
              "maxLength": 48
            }
          },
          "required": [
            "code",
            "communityCode"
          ],
          "description": "首次登录若尚未申请，签发限定为申请/本人状态的身份凭据。已有关联的住户保持原状态。"
        }
      },
      "responses": {
        "E400": {
          "description": "请求格式、筛选区间或游标无效。",
          "content": {
            "application/json": {
              "schema": {
                "$ref": "#/components/schemas/Error"
              },
              "example": {
                "code": "INVALID_REQUEST",
                "message": "请求格式、筛选区间或游标无效。",
                "traceId": "demo-trace-001"
              }
            }
          }
        },
        "E401": {
          "description": "凭据缺失、无效、过期或账号会话失效。",
          "content": {
            "application/json": {
              "schema": {
                "$ref": "#/components/schemas/Error"
              },
              "example": {
                "code": "UNAUTHENTICATED",
                "message": "凭据缺失、无效、过期或账号会话失效。",
                "traceId": "demo-trace-001"
              }
            }
          }
        },
        "E403": {
          "description": "本区资格、操作权限、CSRF 或功能开关未通过。",
          "content": {
            "application/json": {
              "schema": {
                "$ref": "#/components/schemas/Error"
              },
              "examples": {
                "MEMBER_PENDING": {
                  "value": {
                    "code": "MEMBER_PENDING",
                    "message": "住宅申请待审核",
                    "traceId": "demo-trace-001"
                  }
                },
                "MEMBER_REVOKED": {
                  "value": {
                    "code": "MEMBER_REVOKED",
                    "message": "当前成员资格已撤销",
                    "traceId": "demo-trace-001"
                  }
                },
                "FORBIDDEN": {
                  "value": {
                    "code": "FORBIDDEN",
                    "message": "缺少所需权限",
                    "traceId": "demo-trace-001"
                  }
                },
                "CSRF_INVALID": {
                  "value": {
                    "code": "CSRF_INVALID",
                    "message": "请重新获取 CSRF token",
                    "traceId": "demo-trace-001"
                  }
                },
                "FEATURE_DISABLED": {
                  "value": {
                    "code": "FEATURE_DISABLED",
                    "message": "该功能目前关闭",
                    "traceId": "demo-trace-001"
                  }
                }
              }
            }
          }
        },
        "E404": {
          "description": "对象不存在、跨小区或调用人不可见。",
          "content": {
            "application/json": {
              "schema": {
                "$ref": "#/components/schemas/Error"
              },
              "example": {
                "code": "NOT_FOUND",
                "message": "对象不存在、跨小区或调用人不可见。",
                "traceId": "demo-trace-001"
              }
            }
          }
        },
        "E409": {
          "description": "状态、报价、请求键或对象版本冲突。",
          "content": {
            "application/json": {
              "schema": {
                "$ref": "#/components/schemas/Error"
              },
              "examples": {
                "VERSION_CONFLICT": {
                  "value": {
                    "code": "VERSION_CONFLICT",
                    "message": "版本已经变化",
                    "traceId": "demo-trace-001"
                  }
                },
                "OUT_OF_STOCK": {
                  "value": {
                    "code": "OUT_OF_STOCK",
                    "message": "餐食剩余份数不足",
                    "traceId": "demo-trace-001"
                  }
                },
                "TERMS_CHANGED": {
                  "value": {
                    "code": "TERMS_CHANGED",
                    "message": "请重新核对报价",
                    "traceId": "demo-trace-001"
                  }
                },
                "ALREADY_FINAL": {
                  "value": {
                    "code": "ALREADY_FINAL",
                    "message": "该订单已有终态",
                    "traceId": "demo-trace-001"
                  }
                },
                "IDEMPOTENCY_CONFLICT": {
                  "value": {
                    "code": "IDEMPOTENCY_CONFLICT",
                    "message": "同一键已用于其他请求",
                    "traceId": "demo-trace-001"
                  }
                },
                "TURN_IN_PROGRESS": {
                  "value": {
                    "code": "TURN_IN_PROGRESS",
                    "message": "上轮对话处理中",
                    "traceId": "demo-trace-001"
                  }
                },
                "STALE_TURN": {
                  "value": {
                    "code": "STALE_TURN",
                    "message": "对话已更新",
                    "traceId": "demo-trace-001"
                  }
                }
              }
            }
          }
        },
        "E410": {
          "description": "草稿过期或已截单。",
          "content": {
            "application/json": {
              "schema": {
                "$ref": "#/components/schemas/Error"
              },
              "examples": {
                "DRAFT_EXPIRED": {
                  "value": {
                    "code": "DRAFT_EXPIRED",
                    "message": "草稿已过期",
                    "traceId": "demo-trace-001"
                  }
                },
                "CUTOFF_REACHED": {
                  "value": {
                    "code": "CUTOFF_REACHED",
                    "message": "餐食已截单",
                    "traceId": "demo-trace-001"
                  }
                }
              }
            }
          }
        },
        "E413": {
          "description": "图片超过上传上限。",
          "content": {
            "application/json": {
              "schema": {
                "$ref": "#/components/schemas/Error"
              },
              "example": {
                "code": "PHOTO_TOO_LARGE",
                "message": "图片超过上传上限。",
                "traceId": "demo-trace-001"
              }
            }
          }
        },
        "E415": {
          "description": "文件格式不支持。",
          "content": {
            "application/json": {
              "schema": {
                "$ref": "#/components/schemas/Error"
              },
              "example": {
                "code": "UNSUPPORTED_MEDIA_TYPE",
                "message": "文件格式不支持。",
                "traceId": "demo-trace-001"
              }
            }
          }
        },
        "E422": {
          "description": "字段、枚举、条件依赖或业务选择无效。",
          "content": {
            "application/json": {
              "schema": {
                "$ref": "#/components/schemas/Error"
              },
              "example": {
                "code": "VALIDATION_ERROR",
                "message": "字段、枚举、条件依赖或业务选择无效。",
                "traceId": "demo-trace-001"
              }
            }
          }
        },
        "E429": {
          "description": "请求过多，按 Retry-After 秒数等待。",
          "content": {
            "application/json": {
              "schema": {
                "$ref": "#/components/schemas/Error"
              },
              "example": {
                "code": "RATE_LIMITED",
                "message": "请求过多，按 Retry-After 秒数等待。",
                "traceId": "demo-trace-001"
              }
            }
          },
          "headers": {
            "Retry-After": {
              "schema": {
                "type": "integer",
                "format": "int32",
                "minimum": 1
              },
              "description": "等待秒数。"
            }
          }
        },
        "E502": {
          "description": "依赖服务响应不可解析。",
          "content": {
            "application/json": {
              "schema": {
                "$ref": "#/components/schemas/Error"
              },
              "example": {
                "code": "UPSTREAM_FAILURE",
                "message": "依赖服务响应不可解析。",
                "traceId": "demo-trace-001"
              }
            }
          }
        },
        "E503": {
          "description": "依赖暂时不可用。",
          "content": {
            "application/json": {
              "schema": {
                "$ref": "#/components/schemas/Error"
              },
              "example": {
                "code": "SERVICE_UNAVAILABLE",
                "message": "依赖暂时不可用。",
                "traceId": "demo-trace-001"
              }
            }
          }
        },
        "E504": {
          "description": "依赖服务超时。",
          "content": {
            "application/json": {
              "schema": {
                "$ref": "#/components/schemas/Error"
              },
              "example": {
                "code": "UPSTREAM_TIMEOUT",
                "message": "依赖服务超时。",
                "traceId": "demo-trace-001"
              }
            }
          }
        }
      },
      "parameters": {
        "Cursor": {
          "name": "cursor",
          "in": "query",
          "required": false,
          "schema": {
            "type": "string",
            "minLength": 1,
            "maxLength": 1024
          },
          "description": "传回上页 nextCursor。绑定小区、权限域、排序与筛选，条件变更时重新开始。"
        },
        "FromDate": {
          "name": "from",
          "in": "query",
          "required": false,
          "schema": {
            "type": "string",
            "format": "date"
          },
          "description": "北京时间开始自然日（含）"
        },
        "Id": {
          "name": "id",
          "in": "path",
          "required": true,
          "schema": {
            "type": "string",
            "format": "uuid"
          }
        },
        "IdempotencyKey": {
          "name": "Idempotency-Key",
          "in": "header",
          "required": true,
          "schema": {
            "type": "string",
            "minLength": 1,
            "maxLength": 128
          },
          "description": "同一意图及载荷沿用原键。不同载荷复用键返回 409 IDEMPOTENCY_CONFLICT。"
        },
        "Limit": {
          "name": "limit",
          "in": "query",
          "required": false,
          "schema": {
            "type": "integer",
            "format": "int32",
            "minimum": 1,
            "maximum": 100,
            "default": 20
          }
        },
        "Search": {
          "name": "q",
          "in": "query",
          "required": false,
          "schema": {
            "type": "string",
            "minLength": 1,
            "maxLength": 120
          }
        },
        "ServiceDate": {
          "name": "serviceDate",
          "in": "query",
          "required": false,
          "schema": {
            "type": "string",
            "format": "date"
          }
        },
        "Slot": {
          "name": "slot",
          "in": "query",
          "required": false,
          "schema": {
            "type": "string",
            "enum": [
              "lunch",
              "dinner"
            ]
          }
        },
        "Source": {
          "name": "source",
          "in": "query",
          "required": false,
          "schema": {
            "type": "string",
            "enum": [
              "manual",
              "agent"
            ]
          }
        },
        "ToDate": {
          "name": "to",
          "in": "query",
          "required": false,
          "schema": {
            "type": "string",
            "format": "date"
          },
          "description": "北京时间结束日（不含）"
        }
      },
      "securitySchemes": {
        "AdminCookie": {
          "type": "apiKey",
          "in": "cookie",
          "name": "NB_ADMIN_SESSION",
          "description": "同源管理员会话，由登录响应 Set-Cookie 写入。"
        },
        "CsrfHeader": {
          "type": "apiKey",
          "in": "header",
          "name": "X-CSRF-Token",
          "description": "从同源 /api/v1/admin/csrf 获取，绑定当前预登录或登录会话。"
        },
        "MemberBearer": {
          "type": "http",
          "scheme": "bearer",
          "description": "Java 签发的住户凭据。每次从数据库复查资格与小区。"
        },
        "PreAuthCookie": {
          "type": "apiKey",
          "in": "cookie",
          "name": "NB_ADMIN_SESSION",
          "description": "同源浏览器在 GET /api/v1/admin/csrf 得到的预登录 Cookie，登录成功后轮换。"
        }
      }
    }
  },
  "internal": {
    "openapi": "3.0.3",
    "info": {
      "title": "邻里集 · Java / Python 内网协作",
      "version": "1.2.2",
      "description": "设计与联调契约。x-stage 标明验收阶段，x-owner 区分提供服务的系统。金额为人民币分，时刻使用 RFC 3339 偏移。"
    },
    "servers": [
      {
        "url": "/",
        "description": "Swagger UI 所在同源服务"
      }
    ],
    "tags": [
      {
        "name": "对话编排"
      },
      {
        "name": "Java 工具"
      },
      {
        "name": "知识索引"
      }
    ],
    "paths": {
      "/internal/v1/turns": {
        "post": {
          "operationId": "runAgentTurn",
          "summary": "处理本区成员的一轮文本或订单结果回查",
          "tags": [
            "对话编排"
          ],
          "x-stage": "I01",
          "x-owner": "python",
          "security": [
            {
              "ServiceBearer": [],
              "ActorDelegation": []
            }
          ],
          "description": "每次调用（包括重试）校验 Java 服务 Bearer 和本轮 RS256 委托，按 actor.turn 授权并核对成员、小区和会话。text 与 order_result 两种事件互斥。同一小区、成员、会话与 messageId 标识一轮；同载荷重试只产生一次业务效果。建草稿沿用原先持久化的选择和同一 Idempotency-Key；同键异参返回 409 IDEMPOTENCY_CONFLICT。重放规则咨询时重新检索并复核引用，已撤回的版本不再返回。查餐及查本人订单时重新验权、读取当前业务状态，响应可随可见性、库存和履约状态变化。Java 在转发前复核当前成员资格，撤权返回 403。order_result 必须给出属于当前成员和会话的 draftId。Python 仅在已完成的规则咨询中选择性返回 FAQ 计数事件。Java 对同一消息去重，向小程序转发前移除响应中的 event。",
          "x-required-scope": "actor.turn",
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/AgentTurn"
                },
                "example": {
                  "conversationId": "00000000-0000-4000-8000-000000000020",
                  "messageId": "00000000-0000-4000-8000-000000000021",
                  "text": "今晚还有什么饭？",
                  "communityId": "00000000-0000-4000-8000-000000000001",
                  "memberId": "00000000-0000-4000-8000-000000000101"
                }
              }
            }
          },
          "servers": [
            {
              "url": "http://agent:8000",
              "description": "Compose 内网演示；域名按部署映射。"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/ChatReply"
                  },
                  "examples": {
                    "offers": {
                      "summary": "可订餐食",
                      "value": {
                        "conversationId": "00000000-0000-4000-8000-000000000020",
                        "messageId": "00000000-0000-4000-8000-000000000021",
                        "kind": "offers",
                        "text": "今晚可预订番茄牛腩饭。",
                        "citations": [],
                        "offers": [
                          {
                            "offerId": "00000000-0000-4000-8000-000000000301",
                            "title": "番茄牛腩饭",
                            "unitPriceFen": 1800,
                            "remainingQty": 7,
                            "serviceDate": "2026-12-03",
                            "slots": [
                              "lunch",
                              "dinner"
                            ],
                            "cutoffAt": "2026-12-03T17:00:00+08:00",
                            "termsVersion": 1,
                            "pickupNote": "小区东门公共交接点"
                          }
                        ]
                      }
                    },
                    "groundedFaq": {
                      "summary": "规则有据",
                      "value": {
                        "conversationId": "00000000-0000-4000-8000-000000000020",
                        "messageId": "00000000-0000-4000-8000-000000000021",
                        "kind": "sources",
                        "text": "请在订单列出的公共交接点取餐。",
                        "citations": [
                          {
                            "docId": "00000000-0000-4000-8000-000000000700",
                            "version": 2,
                            "section": "取餐地点",
                            "title": "社区取餐规则",
                            "quote": "请在订单列出的公共交接点取餐。"
                          }
                        ],
                        "event": "faq_answered"
                      }
                    },
                    "unansweredFaq": {
                      "summary": "规则缺乏依据",
                      "value": {
                        "conversationId": "00000000-0000-4000-8000-000000000020",
                        "messageId": "00000000-0000-4000-8000-000000000021",
                        "kind": "fallback",
                        "text": "已发布的规则中没有写明这一项。",
                        "citations": [],
                        "actions": [
                          "rules",
                          "contact_admin"
                        ],
                        "event": "faq_unanswered"
                      }
                    },
                    "serviceFallback": {
                      "summary": "服务暂不可用",
                      "value": {
                        "conversationId": "00000000-0000-4000-8000-000000000020",
                        "messageId": "00000000-0000-4000-8000-000000000021",
                        "kind": "fallback",
                        "text": "客服暂时无法完成查询，请稍后再试。",
                        "citations": [],
                        "actions": [
                          "contact_admin"
                        ]
                      }
                    }
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            },
            "429": {
              "$ref": "#/components/responses/E429"
            },
            "502": {
              "$ref": "#/components/responses/E502"
            },
            "503": {
              "$ref": "#/components/responses/E503"
            },
            "504": {
              "$ref": "#/components/responses/E504"
            }
          }
        }
      },
      "/internal/tools/offers": {
        "get": {
          "operationId": "agentListOffers",
          "summary": "查询当前小区实时餐食",
          "tags": [
            "Java 工具"
          ],
          "x-stage": "I01",
          "x-owner": "java",
          "security": [
            {
              "ServiceBearer": [],
              "ActorDelegation": []
            }
          ],
          "x-required-scope": "offers.read",
          "parameters": [
            {
              "$ref": "#/components/parameters/ServiceDate"
            },
            {
              "$ref": "#/components/parameters/Slot"
            },
            {
              "$ref": "#/components/parameters/Search"
            },
            {
              "$ref": "#/components/parameters/Cursor"
            },
            {
              "$ref": "#/components/parameters/Limit"
            }
          ],
          "servers": [
            {
              "url": "http://backend:8080",
              "description": "Compose 内网演示；域名按部署映射。"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/OfferPage"
                  },
                  "example": {
                    "items": [
                      {
                        "offerId": "00000000-0000-4000-8000-000000000301",
                        "title": "番茄牛腩饭",
                        "unitPriceFen": 1800,
                        "remainingQty": 7,
                        "serviceDate": "2026-12-03",
                        "slots": [
                          "lunch",
                          "dinner"
                        ],
                        "cutoffAt": "2026-12-03T17:00:00+08:00",
                        "termsVersion": 1,
                        "pickupNote": "小区东门公共交接点"
                      }
                    ],
                    "nextCursor": null
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            }
          },
          "description": "每次按受托成员、小区与当前资格查询可订餐食；消息重试可能读到新的余量、条款，或已下架的餐食从列表消失。"
        }
      },
      "/internal/tools/my-orders": {
        "get": {
          "operationId": "agentListMyOrders",
          "summary": "查询委托成员本人的订单",
          "tags": [
            "Java 工具"
          ],
          "x-stage": "I01",
          "x-owner": "java",
          "security": [
            {
              "ServiceBearer": [],
              "ActorDelegation": []
            }
          ],
          "x-required-scope": "orders.self.read",
          "parameters": [
            {
              "name": "draftId",
              "in": "query",
              "required": false,
              "schema": {
                "type": "string",
                "format": "uuid"
              },
              "description": "仅恢复本人该草稿的提交结果，最多一条；没有匹配订单返回空数组。"
            },
            {
              "name": "status",
              "in": "query",
              "required": false,
              "schema": {
                "type": "string",
                "enum": [
                  "SUBMITTED",
                  "CANCELLED",
                  "COMPLETED"
                ]
              }
            },
            {
              "$ref": "#/components/parameters/Cursor"
            },
            {
              "$ref": "#/components/parameters/Limit"
            }
          ],
          "servers": [
            {
              "url": "http://backend:8080",
              "description": "Compose 内网演示；域名按部署映射。"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/OrderPage"
                  },
                  "example": {
                    "items": [
                      {
                        "draftId": "00000000-0000-4000-8000-000000000012",
                        "offerId": "00000000-0000-4000-8000-000000000301",
                        "title": "番茄牛腩饭",
                        "unitPriceFen": 1800,
                        "serviceDate": "2026-12-03",
                        "slot": "dinner",
                        "qty": 2,
                        "totalFen": 3600,
                        "cutoffAt": "2026-12-03T17:00:00+08:00",
                        "termsVersion": 1,
                        "source": "manual",
                        "pickupNote": "小区东门公共交接点",
                        "orderId": "00000000-0000-4000-8000-000000000013",
                        "status": "SUBMITTED",
                        "createdAt": "2026-12-03T16:31:00+08:00",
                        "version": 1
                      }
                    ],
                    "nextCursor": null
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            }
          },
          "description": "每次复核受托成员资格，按当前履约状态查询本人订单。指定 draftId 时还须校验草稿所属会话；他人的订单及其他会话的草稿均不可见。"
        }
      },
      "/internal/tools/order-drafts": {
        "post": {
          "operationId": "agentCreateDraft",
          "summary": "按委托身份建草稿",
          "tags": [
            "Java 工具"
          ],
          "x-stage": "I01",
          "x-owner": "java",
          "security": [
            {
              "ServiceBearer": [],
              "ActorDelegation": []
            }
          ],
          "description": "source=agent 来自服务身份；Java 与手动草稿共用业务服务。本端无确认权限。 消息重试重用相同的 Idempotency-Key 和原先的 offerId、slot、qty；再次鉴权后，同键同载荷返回原草稿及其原过期时间，同键异参返回 409 IDEMPOTENCY_CONFLICT。",
          "x-required-scope": "drafts.create",
          "parameters": [
            {
              "$ref": "#/components/parameters/IdempotencyKey"
            }
          ],
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/CreateDraft"
                },
                "example": {
                  "offerId": "00000000-0000-4000-8000-000000000301",
                  "slot": "dinner",
                  "qty": 2
                }
              }
            }
          },
          "servers": [
            {
              "url": "http://backend:8080",
              "description": "Compose 内网演示；域名按部署映射。"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/Draft"
                  },
                  "example": {
                    "draftId": "00000000-0000-4000-8000-000000000012",
                    "offerId": "00000000-0000-4000-8000-000000000301",
                    "title": "番茄牛腩饭",
                    "unitPriceFen": 1800,
                    "serviceDate": "2026-12-03",
                    "slot": "dinner",
                    "qty": 2,
                    "totalFen": 3600,
                    "cutoffAt": "2026-12-03T17:00:00+08:00",
                    "expiresAt": "2026-12-03T16:40:00+08:00",
                    "termsVersion": 1,
                    "source": "agent",
                    "pickupNote": "小区东门公共交接点"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            },
            "410": {
              "$ref": "#/components/responses/E410"
            }
          }
        }
      },
      "/internal/v1/knowledge/{community}/{doc_id}": {
        "put": {
          "operationId": "indexKnowledgeVersion",
          "summary": "按版本幂等索引将要发布的知识",
          "tags": [
            "知识索引"
          ],
          "x-stage": "I01",
          "x-owner": "python",
          "security": [
            {
              "IndexBearer": []
            }
          ],
          "description": "索引任务使用单独知识服务身份。版本引用由 Java 已发布指针决定。相同版本与内容可重放，旧版本不能恢复撤回内容。",
          "x-required-scope": "knowledge.index",
          "parameters": [
            {
              "name": "community",
              "in": "path",
              "required": true,
              "schema": {
                "type": "string",
                "format": "uuid"
              }
            },
            {
              "name": "doc_id",
              "in": "path",
              "required": true,
              "schema": {
                "type": "string",
                "format": "uuid"
              }
            }
          ],
          "requestBody": {
            "required": true,
            "content": {
              "application/json": {
                "schema": {
                  "$ref": "#/components/schemas/KnowledgeVersion"
                }
              }
            }
          },
          "servers": [
            {
              "url": "http://agent:8000",
              "description": "Compose 内网演示；域名按部署映射。"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/IndexReceipt"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            }
          }
        },
        "delete": {
          "operationId": "withdrawIndexedKnowledge",
          "summary": "建立撤回标记并清除检索可见性",
          "tags": [
            "知识索引"
          ],
          "x-stage": "I01",
          "x-owner": "python",
          "security": [
            {
              "IndexBearer": []
            }
          ],
          "description": "索引任务使用单独知识服务身份。版本引用由 Java 已发布指针决定。相同版本与内容可重放，旧版本不能恢复撤回内容。",
          "x-required-scope": "knowledge.index",
          "parameters": [
            {
              "name": "community",
              "in": "path",
              "required": true,
              "schema": {
                "type": "string",
                "format": "uuid"
              }
            },
            {
              "name": "doc_id",
              "in": "path",
              "required": true,
              "schema": {
                "type": "string",
                "format": "uuid"
              }
            },
            {
              "name": "version",
              "in": "query",
              "required": true,
              "schema": {
                "type": "integer",
                "format": "int64",
                "minimum": 1
              },
              "description": "撤回版本；旧版 PUT 或撤回不得覆盖更新版本。"
            }
          ],
          "servers": [
            {
              "url": "http://agent:8000",
              "description": "Compose 内网演示；域名按部署映射。"
            }
          ],
          "responses": {
            "200": {
              "description": "返回当前结果。",
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/IndexReceipt"
                  }
                }
              }
            },
            "400": {
              "$ref": "#/components/responses/E400"
            },
            "401": {
              "$ref": "#/components/responses/E401"
            },
            "403": {
              "$ref": "#/components/responses/E403"
            },
            "404": {
              "$ref": "#/components/responses/E404"
            },
            "409": {
              "$ref": "#/components/responses/E409"
            },
            "422": {
              "$ref": "#/components/responses/E422"
            }
          }
        }
      }
    },
    "components": {
      "schemas": {
        "AgentTurn": {
          "oneOf": [
            {
              "$ref": "#/components/schemas/TextTurn"
            },
            {
              "$ref": "#/components/schemas/ResultTurn"
            }
          ]
        },
        "ChatReply": {
          "oneOf": [
            {
              "$ref": "#/components/schemas/ReplySources"
            },
            {
              "$ref": "#/components/schemas/ReplyClarify"
            },
            {
              "$ref": "#/components/schemas/ReplyOffers"
            },
            {
              "$ref": "#/components/schemas/ReplyDraft"
            },
            {
              "$ref": "#/components/schemas/ReplyOrders"
            },
            {
              "$ref": "#/components/schemas/ReplyText"
            },
            {
              "$ref": "#/components/schemas/ReplyFallback"
            }
          ],
          "discriminator": {
            "propertyName": "kind",
            "mapping": {
              "sources": "#/components/schemas/ReplySources",
              "clarify": "#/components/schemas/ReplyClarify",
              "offers": "#/components/schemas/ReplyOffers",
              "draft": "#/components/schemas/ReplyDraft",
              "orders": "#/components/schemas/ReplyOrders",
              "text": "#/components/schemas/ReplyText",
              "fallback": "#/components/schemas/ReplyFallback"
            }
          }
        },
        "Citation": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "docId": {
              "type": "string",
              "format": "uuid"
            },
            "version": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            },
            "section": {
              "type": "string",
              "minLength": 1,
              "maxLength": 160
            },
            "title": {
              "type": "string",
              "minLength": 1,
              "maxLength": 160
            },
            "quote": {
              "type": "string",
              "minLength": 1,
              "maxLength": 1200
            }
          },
          "required": [
            "docId",
            "version",
            "section",
            "title",
            "quote"
          ]
        },
        "CreateDraft": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "offerId": {
              "type": "string",
              "format": "uuid"
            },
            "slot": {
              "type": "string",
              "enum": [
                "lunch",
                "dinner"
              ]
            },
            "qty": {
              "type": "integer",
              "format": "int32",
              "minimum": 1,
              "maximum": 5
            }
          },
          "required": [
            "offerId",
            "slot",
            "qty"
          ]
        },
        "Draft": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "draftId": {
              "type": "string",
              "format": "uuid"
            },
            "offerId": {
              "type": "string",
              "format": "uuid"
            },
            "title": {
              "type": "string",
              "minLength": 1,
              "maxLength": 100
            },
            "unitPriceFen": {
              "type": "integer",
              "format": "int32",
              "minimum": 0
            },
            "serviceDate": {
              "type": "string",
              "format": "date"
            },
            "slot": {
              "type": "string",
              "enum": [
                "lunch",
                "dinner"
              ]
            },
            "qty": {
              "type": "integer",
              "format": "int32",
              "minimum": 1,
              "maximum": 5
            },
            "totalFen": {
              "type": "integer",
              "format": "int64",
              "minimum": 0
            },
            "cutoffAt": {
              "type": "string",
              "format": "date-time"
            },
            "termsVersion": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            },
            "source": {
              "type": "string",
              "enum": [
                "manual",
                "agent"
              ]
            },
            "pickupNote": {
              "type": "string",
              "minLength": 1,
              "maxLength": 240
            },
            "expiresAt": {
              "type": "string",
              "format": "date-time"
            }
          },
          "required": [
            "draftId",
            "offerId",
            "title",
            "unitPriceFen",
            "serviceDate",
            "slot",
            "qty",
            "totalFen",
            "cutoffAt",
            "termsVersion",
            "source",
            "pickupNote",
            "expiresAt"
          ]
        },
        "Error": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "code": {
              "type": "string",
              "minLength": 1,
              "maxLength": 64,
              "example": "MEMBER_REVOKED"
            },
            "message": {
              "type": "string",
              "minLength": 1,
              "maxLength": 300,
              "example": "当前成员资格已撤销"
            },
            "traceId": {
              "type": "string",
              "minLength": 1,
              "maxLength": 96,
              "example": "demo-trace-001"
            }
          },
          "required": [
            "code",
            "message",
            "traceId"
          ]
        },
        "IndexReceipt": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "version": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            },
            "state": {
              "type": "string",
              "enum": [
                "ready",
                "withdrawn"
              ]
            }
          },
          "required": [
            "version",
            "state"
          ]
        },
        "KnowledgeSection": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "section": {
              "type": "string",
              "minLength": 1,
              "maxLength": 160
            },
            "text": {
              "type": "string",
              "minLength": 1,
              "maxLength": 6000
            }
          },
          "required": [
            "section",
            "text"
          ]
        },
        "KnowledgeVersion": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "version": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            },
            "title": {
              "type": "string",
              "minLength": 1,
              "maxLength": 160
            },
            "sections": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/KnowledgeSection"
              },
              "minItems": 1,
              "maxItems": 100
            }
          },
          "required": [
            "version",
            "title",
            "sections"
          ]
        },
        "Offer": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "offerId": {
              "type": "string",
              "format": "uuid"
            },
            "title": {
              "type": "string",
              "minLength": 1,
              "maxLength": 100
            },
            "unitPriceFen": {
              "type": "integer",
              "format": "int32",
              "minimum": 0
            },
            "remainingQty": {
              "type": "integer",
              "format": "int32",
              "minimum": 0
            },
            "serviceDate": {
              "type": "string",
              "format": "date"
            },
            "slots": {
              "type": "array",
              "items": {
                "type": "string",
                "enum": [
                  "lunch",
                  "dinner"
                ]
              },
              "minItems": 1,
              "maxItems": 2,
              "uniqueItems": true
            },
            "cutoffAt": {
              "type": "string",
              "format": "date-time"
            },
            "termsVersion": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            },
            "pickupNote": {
              "type": "string",
              "minLength": 1,
              "maxLength": 240
            }
          },
          "required": [
            "offerId",
            "title",
            "unitPriceFen",
            "remainingQty",
            "serviceDate",
            "slots",
            "cutoffAt",
            "termsVersion",
            "pickupNote"
          ]
        },
        "OfferPage": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "items": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Offer"
              }
            },
            "nextCursor": {
              "type": "string",
              "minLength": 1,
              "maxLength": 1024,
              "nullable": true
            }
          },
          "required": [
            "items",
            "nextCursor"
          ],
          "description": "末页 nextCursor 为 null。空结果返回空数组。"
        },
        "Order": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "draftId": {
              "type": "string",
              "format": "uuid"
            },
            "offerId": {
              "type": "string",
              "format": "uuid"
            },
            "title": {
              "type": "string",
              "minLength": 1,
              "maxLength": 100
            },
            "unitPriceFen": {
              "type": "integer",
              "format": "int32",
              "minimum": 0
            },
            "serviceDate": {
              "type": "string",
              "format": "date"
            },
            "slot": {
              "type": "string",
              "enum": [
                "lunch",
                "dinner"
              ]
            },
            "qty": {
              "type": "integer",
              "format": "int32",
              "minimum": 1,
              "maximum": 5
            },
            "totalFen": {
              "type": "integer",
              "format": "int64",
              "minimum": 0
            },
            "cutoffAt": {
              "type": "string",
              "format": "date-time"
            },
            "termsVersion": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            },
            "source": {
              "type": "string",
              "enum": [
                "manual",
                "agent"
              ]
            },
            "pickupNote": {
              "type": "string",
              "minLength": 1,
              "maxLength": 240
            },
            "orderId": {
              "type": "string",
              "format": "uuid"
            },
            "status": {
              "type": "string",
              "enum": [
                "SUBMITTED",
                "CANCELLED",
                "COMPLETED"
              ]
            },
            "createdAt": {
              "type": "string",
              "format": "date-time"
            },
            "version": {
              "type": "integer",
              "format": "int64",
              "minimum": 1
            }
          },
          "required": [
            "draftId",
            "offerId",
            "title",
            "unitPriceFen",
            "serviceDate",
            "slot",
            "qty",
            "totalFen",
            "cutoffAt",
            "termsVersion",
            "source",
            "pickupNote",
            "orderId",
            "status",
            "createdAt",
            "version"
          ]
        },
        "OrderPage": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "items": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Order"
              }
            },
            "nextCursor": {
              "type": "string",
              "minLength": 1,
              "maxLength": 1024,
              "nullable": true
            }
          },
          "required": [
            "items",
            "nextCursor"
          ],
          "description": "末页 nextCursor 为 null。空结果返回空数组。"
        },
        "ReplyClarify": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "conversationId": {
              "type": "string",
              "format": "uuid"
            },
            "messageId": {
              "type": "string",
              "format": "uuid"
            },
            "kind": {
              "type": "string",
              "enum": [
                "clarify"
              ]
            },
            "text": {
              "type": "string",
              "minLength": 1,
              "maxLength": 4000
            },
            "citations": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Citation"
              }
            },
            "offers": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Offer"
              }
            }
          },
          "required": [
            "conversationId",
            "messageId",
            "kind",
            "text",
            "citations"
          ]
        },
        "ReplyDraft": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "conversationId": {
              "type": "string",
              "format": "uuid"
            },
            "messageId": {
              "type": "string",
              "format": "uuid"
            },
            "kind": {
              "type": "string",
              "enum": [
                "draft"
              ]
            },
            "text": {
              "type": "string",
              "minLength": 1,
              "maxLength": 4000
            },
            "citations": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Citation"
              }
            },
            "draft": {
              "$ref": "#/components/schemas/Draft"
            }
          },
          "required": [
            "conversationId",
            "messageId",
            "kind",
            "text",
            "citations",
            "draft"
          ]
        },
        "ReplyFallback": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "conversationId": {
              "type": "string",
              "format": "uuid"
            },
            "messageId": {
              "type": "string",
              "format": "uuid"
            },
            "kind": {
              "type": "string",
              "enum": [
                "fallback"
              ]
            },
            "text": {
              "type": "string",
              "minLength": 1,
              "maxLength": 4000
            },
            "citations": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Citation"
              }
            },
            "actions": {
              "type": "array",
              "items": {
                "type": "string",
                "enum": [
                  "rules",
                  "offers",
                  "my_orders",
                  "contact_admin"
                ]
              },
              "minItems": 1
            },
            "event": {
              "type": "string",
              "enum": [
                "faq_unanswered"
              ],
              "description": "该轮规则咨询已完成检索但缺少有效依据。技术故障、鉴权失败、未完成的请求省略此字段。"
            }
          },
          "required": [
            "conversationId",
            "messageId",
            "kind",
            "text",
            "citations",
            "actions"
          ]
        },
        "ReplyOffers": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "conversationId": {
              "type": "string",
              "format": "uuid"
            },
            "messageId": {
              "type": "string",
              "format": "uuid"
            },
            "kind": {
              "type": "string",
              "enum": [
                "offers"
              ]
            },
            "text": {
              "type": "string",
              "minLength": 1,
              "maxLength": 4000
            },
            "citations": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Citation"
              }
            },
            "offers": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Offer"
              }
            }
          },
          "required": [
            "conversationId",
            "messageId",
            "kind",
            "text",
            "citations",
            "offers"
          ]
        },
        "ReplyOrders": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "conversationId": {
              "type": "string",
              "format": "uuid"
            },
            "messageId": {
              "type": "string",
              "format": "uuid"
            },
            "kind": {
              "type": "string",
              "enum": [
                "orders"
              ]
            },
            "text": {
              "type": "string",
              "minLength": 1,
              "maxLength": 4000
            },
            "citations": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Citation"
              }
            },
            "orders": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Order"
              }
            }
          },
          "required": [
            "conversationId",
            "messageId",
            "kind",
            "text",
            "citations",
            "orders"
          ]
        },
        "ReplySources": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "conversationId": {
              "type": "string",
              "format": "uuid"
            },
            "messageId": {
              "type": "string",
              "format": "uuid"
            },
            "kind": {
              "type": "string",
              "enum": [
                "sources"
              ]
            },
            "text": {
              "type": "string",
              "minLength": 1,
              "maxLength": 4000
            },
            "citations": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Citation"
              },
              "minItems": 1
            },
            "event": {
              "type": "string",
              "enum": [
                "faq_answered"
              ],
              "description": "该轮规则答复引用了仍有效的已发布依据，供 Java 计入有据回答。"
            }
          },
          "required": [
            "conversationId",
            "messageId",
            "kind",
            "text",
            "citations"
          ]
        },
        "ReplyText": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "conversationId": {
              "type": "string",
              "format": "uuid"
            },
            "messageId": {
              "type": "string",
              "format": "uuid"
            },
            "kind": {
              "type": "string",
              "enum": [
                "text"
              ]
            },
            "text": {
              "type": "string",
              "minLength": 1,
              "maxLength": 4000
            },
            "citations": {
              "type": "array",
              "items": {
                "$ref": "#/components/schemas/Citation"
              }
            }
          },
          "required": [
            "conversationId",
            "messageId",
            "kind",
            "text",
            "citations"
          ]
        },
        "ResultTurn": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "communityId": {
              "type": "string",
              "format": "uuid"
            },
            "memberId": {
              "type": "string",
              "format": "uuid"
            },
            "conversationId": {
              "type": "string",
              "format": "uuid"
            },
            "messageId": {
              "type": "string",
              "format": "uuid"
            },
            "event": {
              "type": "string",
              "enum": [
                "order_result"
              ]
            },
            "draftId": {
              "type": "string",
              "format": "uuid"
            }
          },
          "required": [
            "communityId",
            "memberId",
            "conversationId",
            "messageId",
            "event",
            "draftId"
          ]
        },
        "TextTurn": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "communityId": {
              "type": "string",
              "format": "uuid"
            },
            "memberId": {
              "type": "string",
              "format": "uuid"
            },
            "conversationId": {
              "type": "string",
              "format": "uuid"
            },
            "messageId": {
              "type": "string",
              "format": "uuid"
            },
            "text": {
              "type": "string",
              "minLength": 1,
              "maxLength": 2000
            }
          },
          "required": [
            "communityId",
            "memberId",
            "conversationId",
            "messageId",
            "text"
          ]
        }
      },
      "responses": {
        "E400": {
          "description": "请求格式、筛选区间或游标无效。",
          "content": {
            "application/json": {
              "schema": {
                "$ref": "#/components/schemas/Error"
              },
              "example": {
                "code": "INVALID_REQUEST",
                "message": "请求格式、筛选区间或游标无效。",
                "traceId": "demo-trace-001"
              }
            }
          }
        },
        "E401": {
          "description": "凭据缺失、无效、过期或账号会话失效。 对话入口缺委托返回 DELEGATION_REQUIRED，委托签名、签发者、受众或有效期错误返回 INVALID_DELEGATION。",
          "content": {
            "application/json": {
              "schema": {
                "$ref": "#/components/schemas/Error"
              },
              "example": {
                "code": "UNAUTHENTICATED",
                "message": "凭据缺失、无效、过期或账号会话失效。",
                "traceId": "demo-trace-001"
              }
            }
          }
        },
        "E403": {
          "description": "本区资格、操作权限、CSRF 或功能开关未通过。 对话入口的委托缺少 actor.turn，或成员、小区、会话与请求不符时，返回 FORBIDDEN。",
          "content": {
            "application/json": {
              "schema": {
                "$ref": "#/components/schemas/Error"
              },
              "examples": {
                "MEMBER_PENDING": {
                  "value": {
                    "code": "MEMBER_PENDING",
                    "message": "住宅申请待审核",
                    "traceId": "demo-trace-001"
                  }
                },
                "MEMBER_REVOKED": {
                  "value": {
                    "code": "MEMBER_REVOKED",
                    "message": "当前成员资格已撤销",
                    "traceId": "demo-trace-001"
                  }
                },
                "FORBIDDEN": {
                  "value": {
                    "code": "FORBIDDEN",
                    "message": "缺少所需权限",
                    "traceId": "demo-trace-001"
                  }
                },
                "CSRF_INVALID": {
                  "value": {
                    "code": "CSRF_INVALID",
                    "message": "请重新获取 CSRF token",
                    "traceId": "demo-trace-001"
                  }
                },
                "FEATURE_DISABLED": {
                  "value": {
                    "code": "FEATURE_DISABLED",
                    "message": "该功能目前关闭",
                    "traceId": "demo-trace-001"
                  }
                }
              }
            }
          }
        },
        "E404": {
          "description": "对象不存在、跨小区或调用人不可见。",
          "content": {
            "application/json": {
              "schema": {
                "$ref": "#/components/schemas/Error"
              },
              "example": {
                "code": "NOT_FOUND",
                "message": "对象不存在、跨小区或调用人不可见。",
                "traceId": "demo-trace-001"
              }
            }
          }
        },
        "E409": {
          "description": "状态、报价、请求键或对象版本冲突。",
          "content": {
            "application/json": {
              "schema": {
                "$ref": "#/components/schemas/Error"
              },
              "examples": {
                "VERSION_CONFLICT": {
                  "value": {
                    "code": "VERSION_CONFLICT",
                    "message": "版本已经变化",
                    "traceId": "demo-trace-001"
                  }
                },
                "OUT_OF_STOCK": {
                  "value": {
                    "code": "OUT_OF_STOCK",
                    "message": "餐食剩余份数不足",
                    "traceId": "demo-trace-001"
                  }
                },
                "TERMS_CHANGED": {
                  "value": {
                    "code": "TERMS_CHANGED",
                    "message": "请重新核对报价",
                    "traceId": "demo-trace-001"
                  }
                },
                "ALREADY_FINAL": {
                  "value": {
                    "code": "ALREADY_FINAL",
                    "message": "该订单已有终态",
                    "traceId": "demo-trace-001"
                  }
                },
                "IDEMPOTENCY_CONFLICT": {
                  "value": {
                    "code": "IDEMPOTENCY_CONFLICT",
                    "message": "同一键已用于其他请求",
                    "traceId": "demo-trace-001"
                  }
                },
                "TURN_IN_PROGRESS": {
                  "value": {
                    "code": "TURN_IN_PROGRESS",
                    "message": "上轮对话处理中",
                    "traceId": "demo-trace-001"
                  }
                },
                "STALE_TURN": {
                  "value": {
                    "code": "STALE_TURN",
                    "message": "对话已更新",
                    "traceId": "demo-trace-001"
                  }
                }
              }
            }
          }
        },
        "E410": {
          "description": "草稿过期或已截单。",
          "content": {
            "application/json": {
              "schema": {
                "$ref": "#/components/schemas/Error"
              },
              "examples": {
                "DRAFT_EXPIRED": {
                  "value": {
                    "code": "DRAFT_EXPIRED",
                    "message": "草稿已过期",
                    "traceId": "demo-trace-001"
                  }
                },
                "CUTOFF_REACHED": {
                  "value": {
                    "code": "CUTOFF_REACHED",
                    "message": "餐食已截单",
                    "traceId": "demo-trace-001"
                  }
                }
              }
            }
          }
        },
        "E422": {
          "description": "字段、枚举、条件依赖或业务选择无效。",
          "content": {
            "application/json": {
              "schema": {
                "$ref": "#/components/schemas/Error"
              },
              "example": {
                "code": "VALIDATION_ERROR",
                "message": "字段、枚举、条件依赖或业务选择无效。",
                "traceId": "demo-trace-001"
              }
            }
          }
        },
        "E429": {
          "description": "请求过多，按 Retry-After 秒数等待。",
          "content": {
            "application/json": {
              "schema": {
                "$ref": "#/components/schemas/Error"
              },
              "example": {
                "code": "RATE_LIMITED",
                "message": "请求过多，按 Retry-After 秒数等待。",
                "traceId": "demo-trace-001"
              }
            }
          },
          "headers": {
            "Retry-After": {
              "schema": {
                "type": "integer",
                "format": "int32",
                "minimum": 1
              },
              "description": "等待秒数。"
            }
          }
        },
        "E502": {
          "description": "依赖服务响应不可解析。",
          "content": {
            "application/json": {
              "schema": {
                "$ref": "#/components/schemas/Error"
              },
              "example": {
                "code": "UPSTREAM_FAILURE",
                "message": "依赖服务响应不可解析。",
                "traceId": "demo-trace-001"
              }
            }
          }
        },
        "E503": {
          "description": "依赖暂时不可用。",
          "content": {
            "application/json": {
              "schema": {
                "$ref": "#/components/schemas/Error"
              },
              "example": {
                "code": "SERVICE_UNAVAILABLE",
                "message": "依赖暂时不可用。",
                "traceId": "demo-trace-001"
              }
            }
          }
        },
        "E504": {
          "description": "依赖服务超时。",
          "content": {
            "application/json": {
              "schema": {
                "$ref": "#/components/schemas/Error"
              },
              "example": {
                "code": "UPSTREAM_TIMEOUT",
                "message": "依赖服务超时。",
                "traceId": "demo-trace-001"
              }
            }
          }
        }
      },
      "parameters": {
        "Cursor": {
          "name": "cursor",
          "in": "query",
          "required": false,
          "schema": {
            "type": "string",
            "minLength": 1,
            "maxLength": 1024
          },
          "description": "传回上页 nextCursor。绑定小区、权限域、排序与筛选，条件变更时重新开始。"
        },
        "IdempotencyKey": {
          "name": "Idempotency-Key",
          "in": "header",
          "required": true,
          "schema": {
            "type": "string",
            "minLength": 1,
            "maxLength": 128
          },
          "description": "同一意图及载荷沿用原键。不同载荷复用键返回 409 IDEMPOTENCY_CONFLICT。"
        },
        "Limit": {
          "name": "limit",
          "in": "query",
          "required": false,
          "schema": {
            "type": "integer",
            "format": "int32",
            "minimum": 1,
            "maximum": 100,
            "default": 20
          }
        },
        "Search": {
          "name": "q",
          "in": "query",
          "required": false,
          "schema": {
            "type": "string",
            "minLength": 1,
            "maxLength": 120
          }
        },
        "ServiceDate": {
          "name": "serviceDate",
          "in": "query",
          "required": false,
          "schema": {
            "type": "string",
            "format": "date"
          }
        },
        "Slot": {
          "name": "slot",
          "in": "query",
          "required": false,
          "schema": {
            "type": "string",
            "enum": [
              "lunch",
              "dinner"
            ]
          }
        }
      },
      "securitySchemes": {
        "ActorDelegation": {
          "type": "apiKey",
          "in": "header",
          "name": "X-Delegation-Token",
          "description": "Java 以 RSA 私钥签发短时 JWT，Python 使用匹配的 RSA PEM 公钥（至少 2048 位）且只接受 RS256。必需 iss、aud、exp、sub、communityId、conversationId、scope；iat 和 nbf 若存在也要核验。校验约定的签发者、本服务受众、有效期和精确 scope；sub 对应 memberId，communityId、conversationId 必须与本轮一致。进入 Python turn 需 actor.turn；Java 工具各自验证工具受众、对应工具 scope 及当前成员资格。"
        },
        "IndexBearer": {
          "type": "http",
          "scheme": "bearer",
          "description": "Java 知识发布任务专用凭据，只授权知识索引。"
        },
        "ServiceBearer": {
          "type": "http",
          "scheme": "bearer",
          "description": "按调用方向配置独立服务身份。经 TLS 或隔离容器网络传输。"
        }
      }
    }
  }
};
