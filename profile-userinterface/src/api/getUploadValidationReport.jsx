import axios from "axios";
import {SUBMISSIONS_API} from "../settings";
import getToken from "./utils/getToken.jsx";

const getUploadValidationReport = async (brokerSubmissionId) => {
    const url = `${SUBMISSIONS_API}${brokerSubmissionId}/validations/files/`;
    try {
        const response = await axios.get(url, {
            headers: {
                Authorization: `Token ${getToken()}`,
            },
        });

        return response.data;
    } catch (error) {
        console.error("Error retrieving upload validation report:", error);
        throw error;
    }
};

export default getUploadValidationReport;
