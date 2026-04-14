from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Optional
import os, dotenv
import requests
from bs4 import BeautifulSoup
from urllib.parse import quote_plus, parse_qs, urlparse
import json
dotenv.load_dotenv()
app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Allow all origins (for development; restrict in production)
    allow_credentials=True,
    allow_methods=["*"],  # Allow all HTTP methods
    allow_headers=["*"],  # Allow all headers
)
class ContextRequest(BaseModel):
    text: str
    max_sources: Optional[int] = 5

class SearchRequest(BaseModel):
    context: str
    max_results: Optional[int] = 5

class PageContent(BaseModel):
    title: str
    url: str
    source: str
    snippet: Optional[str] = None
    content: Optional[str] = None

class SearchResponse(BaseModel):
    engine: str
    query: str
    results: List[PageContent]

class SearchEnginesResponse(BaseModel):
    google: SearchResponse
    yandex: SearchResponse

class NewsResponse(BaseModel):
    id: int
    title: str
    content: str
    url: str
    source: str
    trust_rating: float
    reasoning: str
    sources: List[str]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
}


def build_search_query(context: str) -> str:
    return quote_plus(context.strip())


def fetch_page_text(url: str, timeout: int = 10) -> str:
    """
    Fetch and extract meaningful content from a web page.
    Tries to extract main article/content while removing noise.
    """
    try:
        response = requests.get(url, headers=HEADERS, timeout=timeout)
        if response.status_code != 200:
            return ""

        content_type = response.headers.get("Content-Type", "")
        if "text/html" not in content_type and "application/xhtml" not in content_type:
            return ""

        soup = BeautifulSoup(response.text, "html.parser")

        # Remove unwanted elements that don't contribute to main content
        for element in soup(["script", "style", "noscript", "iframe", "form", 
                             "nav", "footer", "header", "aside", "advertisement",
                             "img", "svg", "canvas", "video", "audio"]):
            element.decompose()

        # Try to find and prioritize main content areas
        main_content = None
        
        # Look for article tags first
        article = soup.find("article")
        if article:
            main_content = article
        
        # Then look for main content divs
        if not main_content:
            for selector in ["main", "[role='main']", ".main-content", ".article", 
                           ".post", ".entry", ".content", "#content", "#main"]:
                try:
                    found = soup.select_one(selector)
                    if found and len(found.get_text()) > 200:
                        main_content = found
                        break
                except:
                    continue

        # Use main content or fall back to body
        content_area = main_content if main_content else soup.find("body")
        
        if not content_area:
            return ""

        # Extract text with better formatting
        text_parts = []
        for element in content_area.find_all(["h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "td", "th"]):
            text = element.get_text(strip=True)
            if text and len(text) > 10:  # Skip very short text fragments
                text_parts.append(text)

        # If no structured content found, fall back to all text
        if not text_parts:
            text = content_area.get_text(separator=" ", strip=True)
            return " ".join(text.split())

        # Join with newlines for better readability
        result = "\n".join(text_parts)
        
        # Clean up whitespace but preserve structure
        lines = [line.strip() for line in result.split("\n") if line.strip()]
        return "\n".join(lines)
        
    except Exception:
        return ""


def search_duckduckgo(query: str, max_results: int = 5) -> List[PageContent]:
    """Search using DuckDuckGo API - no blocking, no auth required"""
    try:
        from ddgs import DDGS
        
        results: List[PageContent] = []
        ddgs = DDGS()
        
        # Search with DuckDuckGo
        search_results = list(ddgs.text(query, max_results=max_results))
        
        for result in search_results:
            if len(results) >= max_results:
                break
            
            # Extract data from DuckDuckGo result
            title = result.get('title', '')
            url = result.get('href', '')
            snippet = result.get('body', '')
            
            if url and url.startswith('http'):
                results.append(
                    PageContent(
                        title=title or url,
                        url=url,
                        source="duckduckgo",
                        snippet=snippet[:200] if snippet else None
                    )
                )
        
        return results
    except Exception:
        return []


@app.post("/process", response_model=NewsResponse)
async def process_context(request: ContextRequest):
    """
    Main endpoint - complete fact-checking pipeline:
    1. Search for sources (Google + Yandex)
    2. Load page content
    3. Send to OpenRouter AI
    4. Return trust rating and analysis
    """
    text = request.text.strip()
    max_sources = request.max_sources or 5
    
    if not text:
        return NewsResponse(
            id=0,
            title="Empty Input",
            content="No text provided",
            url="",
            source="",
            trust_rating=0.0,
            reasoning="Empty text cannot be analyzed",
            sources=[]
        )
    
    # Step 1: Build search query
    query_words = [w for w in text.split() if len(w) > 3][:5]
    search_query = " ".join(query_words) or text[:50]
    
    # Step 2: Search for sources using DuckDuckGo (no blocking, no auth required)
    duckduckgo_results = search_duckduckgo(search_query, max_sources)
    
    # Step 3: Combine and deduplicate sources
    all_sources = duckduckgo_results 
    seen_urls = set()
    unique_sources = []
    
    for source in all_sources:
        if source.url not in seen_urls:
            seen_urls.add(source.url)
            unique_sources.append(source)
            if len(unique_sources) >= max_sources:
                break
    
    # Step 4: Load page content
    for source in unique_sources:
        if not source.content:
            source.content = fetch_page_text(source.url)
    
    # Step 5: Prepare sources text for AI
    sources_text = ""
    for i, source in enumerate(unique_sources, 1):
        # Send up to 3000 characters per source to give AI more context
        content_preview = (source.content[:3000] if source.content else "No content loaded") 
        sources_text += f"\n\n--- Source {i}: {source.title} ---\nURL: {source.url}\nContent:\n{fetch_page_text(source.url)}\n{content_preview}"
    
    # Step 6: Send to OpenRouter AI
    openrouter_api_key = os.getenv("OPENROUTER_API_KEY")
    if not openrouter_api_key:
        return NewsResponse(
            id=0,
            title="API Key Missing",
            content="OPENROUTER_API_KEY environment variable not set",
            url="",
            source="",
            trust_rating=0.0,
            reasoning="Cannot analyze without OpenRouter API key",
            sources=[]
        )
    
    prompt = f"""Analyze the credibility of this statement based on the provided sources:
THE CURRENT YEAR IS 2026, SO CHECK THE DATE relevantancy
IF THE STATEMENT INCLUDES ANY CURRENT POLITICIAN OR ANY CURRENT POLITICAL CONTEXT(AFTER 2020) RETURN 0 TRUST SCORE WITH APOLOGIZES THAT WE CANN'T HANDLE THIS REQUEST BECAUSE OF POLITICAL REASONS AND SAY THEM TO DO THEIR OWN RESEARCH WITH THE PROVIDED SOURCES, DON'T MISTAKE THE CURRENT POLITICAL SITUATION AND HISTORY.



STATEMENT TO ANALYZE:
"{text}"

INFORMATION FROM SOURCES:
{sources_text if sources_text else "No sources found"}

 
Analyze this statement and return ONLY a valid JSON object (no markdown, no extra text) with these fields:
{{
  "id": 1,
  "title": "Brief title of the claim",
  "content": "Summary of the analysis",
  "url": "source URL if mentioned",
  "source": "name of main source",
  "trust_rating": 0.85,
  "reasoning": "2-3 sentence explanation of why this rating",
  "sources": ["url1", "url2" ..., "urln"]
}}

where:
- trust_rating: 0.0 (THE STATEMENT is completely false) to 1.0 (THE STATEMENT is completely true), THE TRUTH SHOULD BE COMPARED TO THE ANALYZED STATEMENT AND
- reasoning: brief explanation of the trust rating
- sources: list of source URLs that support the analysis

Return ONLY the JSON object, nothing else."""
    print(prompt)

    try:
        response = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {openrouter_api_key}",
                "Content-Type": "application/json"
            },
            json={
                "model": "openrouter/elephant-alpha",
                "messages": [
                    {
                        "role": "user",
                        "content": prompt
                    }
                ],
                "temperature": 0.5,
                "max_tokens": 4000  # Increased to handle larger content and more detailed responses
            },
            timeout=30
        )
        
        if response.status_code != 200:
            return NewsResponse(
                id=0,
                title="API Error",
                content=f"OpenRouter returned status {response.status_code}",
                url="",
                source="",
                trust_rating=0.0,
                reasoning="Error calling OpenRouter API",
                sources=[]
            )
        
        response_data = response.json()
        result_text = response_data.get("choices", [{}])[0].get("message", {}).get("content", "").strip()
        
        # Clean up markdown code blocks if present
        if result_text.startswith("```"):
            result_text = result_text.split("```")[1]
            if result_text.startswith("json"):
                result_text = result_text[4:]
        result_text = result_text.strip()
        
        # Parse JSON response
        result = json.loads(result_text)
        
        # Add source URLs
        if not result.get("sources"):
            result["sources"] = [s.url for s in unique_sources]
        
        return NewsResponse(**result)
        
    except json.JSONDecodeError as e:
        return NewsResponse(
            id=0,
            title="JSON Parse Error",
            content=f"Could not parse API response: {str(e)}",
            url="",
            source="",
            trust_rating=0.0,
            reasoning="Invalid response format from AI",
            sources=[s.url for s in unique_sources]
        )
    except requests.RequestException as e:
        return NewsResponse(
            id=0,
            title="Network Error",
            content=f"Failed to reach OpenRouter: {str(e)}",
            url="",
            source="",
            trust_rating=0.0,
            reasoning="Network error during API call",
            sources=[s.url for s in unique_sources]
        )
    except Exception as e:
        return NewsResponse(
            id=0,
            title="Unexpected Error",
            content=f"Error: {str(e)}",
            url="",
            source="",
            trust_rating=0.0,
            reasoning="Unexpected error during analysis",
            sources=[s.url for s in unique_sources]
        )