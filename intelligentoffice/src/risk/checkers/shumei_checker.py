"""Shumei Checker - Third-party content moderation via Shumei API.

数美内容审核接口封装
"""

import hashlib
import json
from typing import Any, Optional
import httpx
from src.gateway.routes.auth import logout
from src.risk.checkers.base import BaseChecker
from src.risk.schema import RiskCheckResult, RiskAction, RiskLevel, RiskCategory
from src.app.config import settings


class ShumeiChecker(BaseChecker):
    """Shumei API integration for content moderation.
    
    API Documentation: https://www.shumei.tech/
    """
    
    def __init__(
        self,
        enabled: bool = True,
        api_url: Optional[str] = None,
        app_id: Optional[str] = None,
        access_key: Optional[str] = None,
        timeout: int = 5,
    ):
        """Initialize Shumei checker.
        
        Args:
            api_url: Shumei API base URL
            app_id: Shumei application ID
            access_key: Shumei application secret
            timeout: API request timeout in seconds
            enabled: Whether this checker is enabled
        """
        super().__init__(enabled=enabled)
        self.api_url = api_url or settings.SHUMEI_API_URL
        self.app_id = app_id or settings.SHUMEI_APP_ID
        self.access_key = access_key or settings.SHUMEI_ACCESS_KEY
        self.timeout = timeout or 5
        
    def _generate_signature(self, timestamp: str) -> str:
        pass
    
    def _get_headers(self) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
        }
    
    async def check_text(
        self,
        content: str,
        context: Optional[dict[str, Any]] = None
    ) -> RiskCheckResult:
        """Check text content for violations.
        
        Args:
            content: Text content to check
            context: Additional context. maybe like user_id
            
        Returns:
            RiskCheckResult with moderation result
        """
        if not self.enabled:
            return RiskCheckResult.allow("Shumei checker disabled")
        
        if not content or not content.strip():
            return RiskCheckResult.allow()
        
        token = hashlib.sha1(content.encode()).hexdigest()
        payload = {
            'accessKey': self.access_key,
            'appId': self.app_id,
            'eventId': 'default',
            # 'type': 'NEWS',
            'type': 'SOCIAL',
            'data': {
                'text': content,
                'tokenId': token,
                'channel': 'AItext',
            }
        }
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                url = f"{self.api_url}{settings.SHUMEI_TEXT_API}"
                response = await client.post(
                    url,
                    json=payload,
                    headers=self._get_headers()
                )
                
                if response.status_code != 200:
                    # API error, allow content but log
                    print(f"Shumei API error: {response.status_code}")
                    return RiskCheckResult.allow(f"API check failed: {response.status_code}")
                
                result = response.json()
                if result.get('riskLevel') == 'REJECT':
                    detail = json.loads(result.get('detail', '{}'))
                    # logger.warning(detail)
                    # if '涉政' in detail['description'] or '涉政' in detail['descriptionV2']:
                    if detail.get('riskType') == 100:
                        # 涉政
                        return RiskCheckResult.block(message="你好，这个问题我暂时无法回答，让我们换个话题再聊聊吧。", category=RiskCategory.POLITICS)
                    elif detail.get('riskType') == 200:
                        return RiskCheckResult.block(message="你好，这个问题我暂时无法回答，让我们换个话题再聊聊吧。", category=RiskCategory.ILLEGAL)
                    elif detail.get('matchedList'):
                        return RiskCheckResult.block(message="你好，这个问题我暂时无法回答，让我们换个话题再聊聊吧。", category=RiskCategory.SENSITIVE)
                    else:
                        return RiskCheckResult.allow("Content passed moderation")
                elif result.get('code', 0) != 1100:
                    logger.warning(result)
                    return RiskCheckResult.allow("API timeout")
                else:
                    # logger.debug(rsp)
                    return RiskCheckResult.allow("Content passed moderation")

        except httpx.TimeoutException:
            print("Shumei API timeout")
            return RiskCheckResult.allow("API timeout")
        except Exception as e:
            print(f"Shumei API exception: {e}")
            return RiskCheckResult.allow(f"API error {str(e)}")

    async def check_image(
        self,
        image_url: str,
        user_id: Optional[str] = None,
        context: Optional[dict[str, Any]] = None
    ) -> RiskCheckResult:
        """Check image content for violations.
        
        Args:
            image_url: URL of the image to check
            user_id: User identifier for tracking
            context: Additional context
            
        Returns:
            RiskCheckResult with moderation result
        """
        if not self.enabled:
            return RiskCheckResult.allow("Shumei checker disabled")
        
        if not image_url:
            return RiskCheckResult.allow()
        
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                url = f"{self.api_url}{settings.SHUMEI_IMAGE_API}"
                
                payload = {
                    "type": "IMAGE",
                    "url": image_url,
                    "data": {
                        "tokenId": user_id or "anonymous",
                    }
                }
                
                response = await client.post(
                    url,
                    json=payload,
                    headers=self._get_headers()
                )
                
                if response.status_code != 200:
                    print(f"Shumei Image API error: {response.status_code}")
                    return RiskCheckResult.allow(f"API check failed: {response.status_code}")
                
                result = response.json()
                return self._parse_image_result(result, image_url)
                
        except httpx.TimeoutException:
            print("Shumei Image API timeout")
            return RiskCheckResult.allow("API timeout")
        except Exception as e:
            print(f"Shumei Image API exception: {e}")
            return RiskCheckResult.allow(f"API error: {str(e)}")
    
    def _parse_image_result(self, result: dict, image_url: str) -> RiskCheckResult:
        """Parse Shumei image moderation API result.
        
        Args:
            result: API response dict
            image_url: Original image URL
            
        Returns:
            RiskCheckResult based on API result
        """
        code = result.get("code")
        if code != 1100:
            return RiskCheckResult.allow(f"API returned code: {code}")
        
        risk_level = result.get("riskLevel", "PASS")
        risk_label1 = result.get("riskLabel1", "")
        risk_description = result.get("riskDescription", "")
        
        if risk_level == "PASS":
            return RiskCheckResult.allow("Image passed moderation")
        
        elif risk_level == "REVIEW":
            return RiskCheckResult.warn(
                message="Image flagged for review",
                category=self._map_category(risk_label1),
                details={
                    "risk_label": risk_label1,
                    "description": risk_description,
                    "image_url": image_url
                }
            )
        
        elif risk_level == "REJECT":
            return RiskCheckResult.block(
                message=f"Image blocked: {risk_description}",
                category=self._map_category(risk_label1),
                level=RiskLevel.HIGH,
                details={
                    "risk_label": risk_label1,
                    "description": risk_description,
                    "image_url": image_url
                }
            )
        
        return RiskCheckResult.allow()
    
    async def check(
        self,
        content: str,
        context: Optional[dict[str, Any]] = None
    ) -> RiskCheckResult:
        """Check content using Shumei API.
        
        This is a convenience method that calls check_text.
        
        Args:
            content: The text content to check
            context: Additional context
            
        Returns:
            RiskCheckResult with moderation result
        """
        return await self.check_text(content, context)
    
    async def check_images(
        self,
        image_urls: list[str],
        user_id: Optional[str] = None,
        context: Optional[dict[str, Any]] = None
    ) -> RiskCheckResult:
        """Check multiple images for violations.
        
        Args:
            image_urls: List of image URLs to check
            user_id: User identifier
            context: Additional context
            
        Returns:
            RiskCheckResult with combined results
        """
        
        for image_url in image_urls:
            result = await self.check_image(image_url, user_id, context)
            if result.action in (RiskAction.BLOCK, RiskAction.FILTER):
                return result
        
        return RiskCheckResult.allow("All images passed moderation")
