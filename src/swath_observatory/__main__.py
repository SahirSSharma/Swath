import uvicorn


def main():
    uvicorn.run("swath_observatory.app:app", host="127.0.0.1", port=8790)


if __name__ == "__main__":
    main()
